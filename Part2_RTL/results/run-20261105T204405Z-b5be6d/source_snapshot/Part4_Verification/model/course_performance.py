"""Observe actual transactions, then cross-check this fixed course schedule.

No Torch dependency and no contribution to DUT computation. Counts are derived
from edge observations; analytic expectations fail closed on missing activity.
"""
import csv
import hashlib
from collections import Counter
from pathlib import Path

from Part4_Verification.model.course_integer import direct_conv2d, kernel_words, relu_tensor, spatial_words, write_hex_words

FIELDS = ('cycle,state,operation,cmd_valid,cmd_ready,l1_en,l1_we,l1_addr,psum_en,'
          'psum_we,psum_addr,array_start,array_busy,exec_cycle,array_out_valid,'
          'fifo_push,fifo_pop,fifo_count,active_macs').split(',')
BOOLEAN = ('cmd_valid','cmd_ready','l1_en','l1_we','psum_en','psum_we',
           'array_start','array_busy','array_out_valid','fifo_push','fifo_pop')
STATES = {0:'idle',1:'dispatch',2:'l1_write',3:'l1_read',4:'l1_response',
          5:'weight_read',6:'weight_capture',7:'weight_shift',8:'activation_read',
          9:'activation_capture',10:'array_start',11:'array_wait',12:'ofifo_store',
          13:'sfu_source_read',14:'sfu_source_capture',15:'sfu_destination_read',
          16:'sfu_destination_capture',17:'sfu_write',18:'psum_read',
          19:'psum_response',20:'psum_initialize'}


def require(ok, message):
    if not ok:
        raise ValueError('performance: ' + message)


def valid_neighbors(height, width):
    return sum(0 <= y+dy < height and 0 <= x+dx < width
               for y in range(height) for x in range(width)
               for dy in (-1,0,1) for dx in (-1,0,1))


def memory_counts(events):
    c = Counter()
    for e in events:
        if e['l1_en']:
            direction = 'write' if e['l1_we'] else 'read'
            address = e['l1_addr']
            category = 'weight' if address < 72 else 'padding' if address == 254 else 'activation'
            c['l1_'+direction+'_words'] += 1
            c['l1_'+category+'_'+direction+'_words'] += 1
        if e['psum_en']:
            direction = 'write' if e['psum_we'] else 'read'
            c['psum_'+direction+'_words'] += 1
            c['psum_'+('temporary' if e['psum_addr'] == 255 else 'accumulator')+'_'+direction+'_words'] += 1
            c['psum_opcode_'+str(e['operation'])+'_'+direction+'_words'] += 1
    for memory, byte_width in (('l1',4),('psum',32)):
        for direction in ('read','write'):
            key=memory+'_'+direction+'_words'
            c[key] += 0
            c[memory+'_'+direction+'_bytes'] = byte_width*c[key]
    return dict(c)


def analyze_performance(trace_path, events_path, height, width, *, variant='personal_reference'):
    require(variant in ('personal_reference','optimized_candidate'), 'unknown variant')
    require(height > 0 and width > 0 and height*width <= 182, 'invalid shape')
    trace_path, events_path = Path(trace_path), Path(events_path)
    trace=[]
    for sequence,line in enumerate(trace_path.read_text(encoding='ascii').splitlines(),1):
        fields=line.split()
        require(len(fields)==7 and all(x.isdecimal() for x in fields), 'malformed command trace')
        row=list(map(int,fields))
        require(row[0]==sequence and row[5]<=row[6], 'bad command sequence/interval')
        require(not trace or trace[-1][6]<row[5], 'overlapping commands')
        trace.append(row)
    require(bool(trace), 'empty trace')
    with events_path.open(encoding='ascii',newline='') as stream:
        reader=csv.DictReader(stream)
        require(reader.fieldnames==FIELDS,'event header differs')
        events=[]
        for raw in reader:
            require(set(raw)==set(FIELDS) and all(isinstance(v,str) and v.isdecimal() for v in raw.values()),'malformed/unknown event')
            e={k:int(v) for k,v in raw.items()}
            require(all(e[k] in (0,1) for k in BOOLEAN),'nonbinary control')
            require(e['state'] in STATES and 0<=e['operation']<=11, 'invalid state/operation')
            require(0<=e['fifo_count']<=2 and 0<=e['active_macs']<=64, 'invalid FIFO/MAC count')
            require(0<=e['l1_addr']<=255 and 0<=e['psum_addr']<=255,'invalid memory address')
            require(e['array_busy'] or e['active_macs']==0,'MAC without array busy')
            require(not events or e['cycle']==events[-1]['cycle']+1,'missing/duplicate event cycle')
            events.append(e)
    first,last=trace[0][5],trace[-1][6]
    require(bool(events) and events[0]['cycle']<=first and events[-1]['cycle']>=last,'events do not cover full window')
    by_cycle={e['cycle']:e for e in events}
    window=[by_cycle[t] for t in range(first,last+1)]
    pixels=height*width
    for e in window:
        state=e['state']
        allowed_ops={2:(1,),5:(3,),6:(3,),7:(4,),8:(5,),9:(5,),10:(6,),11:(6,),
                     12:(7,),13:(8,9),14:(8,9),15:(8,),16:(8,),17:(8,9),18:(10,),19:(10,),20:(11,)}
        require(state not in allowed_ops or e['operation'] in allowed_ops[state],'state/operation classification')
        require(e['l1_en']==int(state in (2,5,8)) and e['l1_we']==int(state==2),'L1 state/enable classification')
        require(e['psum_en']==int(state in (12,13,15,17,18,20)) and e['psum_we']==int(state in (12,17,20)),'psum state/enable classification')
        require(e['array_start']==int(state==10),'array start state')
        require(not e['array_busy'] or state==11,'array busy outside EXEC wait')
        require(e['fifo_pop']==int(state==12) and e['fifo_push']==int(state==11 and e['array_out_valid']==1),'FIFO state/enable classification')
        if e['l1_en']:
            require(e['l1_addr']<72+pixels or e['l1_addr']==254,'L1 address outside allocated words')
        if e['psum_en']:
            require(e['psum_addr']<pixels or e['psum_addr']==255,'psum address outside allocated words')
    require(sum(e['cmd_valid'] and e['cmd_ready'] for e in window)==len(trace),'handshake count mismatch')
    ending_state={1:2,3:6,4:7,5:9,6:11,7:12,8:17,9:17,10:19,11:20}
    for _,op,address,aux,phase,start,end in trace:
        require(op in ending_state and 0<=phase<=9,'unsupported command/phase')
        a,b=by_cycle[start],by_cycle[end]
        require(a['state']==0 and a['cmd_valid']==1 and a['cmd_ready']==1,'acceptance mismatch')
        require(end>start and by_cycle[start+1]['operation']==op,'latched operation mismatch')
        require(b['state']==ending_state[op] and b['operation']==op,'completion state mismatch')
        require(op!=6 or b['array_out_valid']==1,'EXEC completion without output')
        require(phase=={1:1,3:2,4:3,5:4,6:5,7:6,8:7,9:8,10:9,11:0}[op],'command phase mismatch')
        consumed=[by_cycle[t] for t in range(start+1,end+1)]
        require(all(e['operation']==op for e in consumed),'operation changed during command')
        if op==3: require(address<72,'weight read outside weight allocation')
        if op==5: require(72<=address<72+pixels or address==254,'activation read outside allocation')
        if op in (9,10,11): require(address<pixels,'output address outside allocation')
        if op==7: require(address==255,'OFIFO must write temporary')
        if op==8: require(address==255 and aux<pixels,'SFU accumulation address mismatch')
        l1=[(e['l1_we'],e['l1_addr']) for e in consumed if e['l1_en']]
        psum=[(e['psum_we'],e['psum_addr']) for e in consumed if e['psum_en']]
        wanted_l1=[(int(op==1),address)] if op in (1,3,5) else []
        wanted_psum={7:[(1,address)],8:[(0,address),(0,aux),(1,aux)],9:[(0,address),(1,address)],10:[(0,address)],11:[(1,address)]}.get(op,[])
        require(l1==wanted_l1 and psum==wanted_psum,'memory transactions differ from command')
    for previous,current in zip(window,window[1:]):
        require(current['fifo_count']==previous['fifo_count']+previous['fifo_push']-previous['fifo_pop'],'FIFO occupancy progression')
        require(not previous['fifo_push'] or previous['fifo_count']<2,'FIFO overflow')
        require(not previous['fifo_pop'] or previous['fifo_count']>0,'FIFO underflow')
    valid=valid_neighbors(height,width)
    launches=9*pixels if variant=='personal_reference' else valid
    op_counts=Counter(row[1] for row in trace)
    expected={1:73+pixels,3:72,4:9,5:launches,6:launches,7:launches,8:launches,9:pixels,10:2*pixels,11:pixels}
    require(dict(op_counts)==expected,'command counts differ from schedule')
    require(Counter(row[2] for row in trace if row[1]==3)==dict.fromkeys(range(72),1),'weight words reloaded or missing')
    raw_reads,final_reads,relu_addresses=Counter(),Counter(),set()
    for row in trace:
        op,address=row[1:3]
        if op==9:
            require(raw_reads[address]==1 and address not in relu_addresses,'ReLU before raw check or repeated ReLU')
            relu_addresses.add(address)
        elif op==10:
            (final_reads if address in relu_addresses else raw_reads)[address]+=1
    require(raw_reads==dict.fromkeys(range(pixels),1) and final_reads==dict.fromkeys(range(pixels),1),'raw/final output read coverage')
    memory=memory_counts(window)
    memory['raw_verification_read_words']=sum(raw_reads.values())
    memory['final_output_read_words']=sum(final_reads.values())
    expected_memory={'l1_write_words':73+pixels,'l1_read_words':72+launches,
                     'l1_weight_write_words':72,'l1_weight_read_words':72,
                     'l1_activation_write_words':pixels,'l1_activation_read_words':valid,
                     'l1_padding_write_words':1,'l1_padding_read_words':launches-valid,
                     'psum_read_words':2*launches+3*pixels,'psum_write_words':2*launches+2*pixels,
                     'psum_temporary_write_words':launches,'psum_temporary_read_words':launches,
                     'psum_opcode_11_write_words':pixels,'psum_opcode_8_read_words':2*launches,
                     'psum_opcode_8_write_words':launches,'psum_opcode_9_read_words':pixels,
                     'psum_opcode_9_write_words':pixels,'psum_opcode_10_read_words':2*pixels}
    for key,value in expected_memory.items():
        require(memory.get(key,0)==value,f'{key}: {memory.get(key,0)} != {value}')
    states=Counter(STATES[e['state']] for e in window)
    require(states['weight_shift']==72,'weight shift count')
    starts=sum(e['array_start'] for e in window)
    busy=[e for e in window if e['array_busy']]
    busy_steps=Counter(e['exec_cycle'] for e in busy)
    require(starts==launches and busy_steps==dict.fromkeys(range(16),launches),'array launch/busy steps')
    macs=sum(e['active_macs'] for e in window)
    require(macs==64*launches,'PE MAC enables mismatch')
    require(sum(e['fifo_push'] for e in window)==launches and sum(e['fifo_pop'] for e in window)==launches,'FIFO transaction mismatch')
    occupancy=sum(row[6]-row[5]+1 for row in trace)
    compute_first=next(row[5] for row in trace if row[1]==11)
    compute_last=max(row[6] for row in trace if row[1]==9)
    compute=[e for e in window if compute_first<=e['cycle']<=compute_last]
    return {
        'schema':'course-performance-v1','variant':variant,'shape':[1,8,height,width],
        'total_cycles':last-first+1,'first_accepted_cycle':first,'last_completed_cycle':last,
        'boundary':'first weight write accepted through last final read completed, inclusive; includes raw verification reads and TB gaps',
        'compute_window':{'cycles':compute_last-compute_first+1,'first':compute_first,'last':compute_last,
                          'boundary':'first psum initialize accepted through last ReLU completed; includes raw verification reads',
                          'memory':memory_counts(compute)},
        'commands':len(trace),'command_occupancy_cycles':occupancy,'intercommand_gap_cycles':last-first+1-occupancy,
        'state_cycles':dict(states),'state_cycles_are_mutually_exclusive':True,
        'opcode_counts':dict(op_counts),'memory':memory,
        'weights':{'initial_l1_words':memory['l1_weight_write_words'],'l1_to_l0_words':memory['l1_weight_read_words'],
                   'pe_shift_word_cycles':states['weight_shift'],'kernel_install_commands':op_counts[4],
                   'repeated_l1_to_l0_reads_of_same_weight_address':0},
        'array':{'launches':starts,'busy_cycles':len(busy),'busy_step_histogram':dict(busy_steps),
                 'injection_segment_cycles':sum(e['exec_cycle']<8 for e in busy),
                 'drain_segment_cycles':sum(e['exec_cycle']>=8 for e in busy),
                 'cycles_with_valid_mac':sum(e['active_macs']>0 for e in window),
                 'note':'injection/drain partition busy; both overlap MAC, control and memory observations; do not sum across these views'},
        'fifo':{'pushes':launches,'pops':launches,'maximum_observed_occupancy':max(e['fifo_count'] for e in window),'capacity_vectors':2},
        'macs':{'nominal_dense_including_padding':pixels*576,'nonpadding_geometric':valid*64,
                'observed_pe_mac_enables':macs,'note':'nonpadding does not mean nonzero data'},
        'complete_output_values':pixels*8,
        'frequency_hz':None,'latency_seconds_estimate':None,'power_watts':None,'board_measurement':None,
        'source_sha256':{p.name:hashlib.sha256(p.read_bytes()).hexdigest() for p in (trace_path,events_path)}
    }


def write_synthetic_case(directory,height,width):
    """Hand-checkable 1x1: A=1..8, each output's weights=(oc-4).

    Only center contributes: raw outputs -144,-108,-72,-36,0,36,72,108.
    Larger shapes are synthetic geometry/numeric regressions, not VGG captures.
    """
    directory=Path(directory)
    directory.mkdir(parents=True,exist_ok=False)
    activation=[[[((ic+3*y+5*x)%15)+1 for x in range(width)] for y in range(height)] for ic in range(8)]
    weight=[[[[oc-4 for _ in range(3)] for _ in range(3)] for _ in range(8)] for oc in range(8)]
    raw=direct_conv2d(activation,weight,padding=1)
    if height==width==1:
        require([c[0][0] for c in raw]==[-144,-108,-72,-36,0,36,72,108],'tiny independent arithmetic')
    for name,words,bits in (
            ('input.txt',spatial_words(activation,4),32),('weight.txt',kernel_words(weight),32),
            ('raw_psum.txt',spatial_words(raw,32),256),('psum.txt',spatial_words(relu_tensor(raw),32),256)):
        write_hex_words(directory/name,words,bits)
    return {'index':f'synthetic-{height}x{width}','input_shape':[1,8,height,width],
            'output_shape':[1,8,height,width],'source':'synthetic hand-checkable geometry, not VGG'}
