`timescale 1ns/1ps
`default_nettype none

// Four or eight cores, one issue port. Job 0 populates the weight store. Job 1
// reloads the input, keeps the mapping, and must send no weight packets.
// Always check the full raw debug channel AND the tagged host response.
module packed_perf_tb #(
    parameter TILES = 8,
    parameter CORES = 4,
    parameter RAW_OUTPUT = 0
);
    localparam [2:0] ALLOC=0, WRITE=1, START=2, READ=3, RELEASE=4, WRITE_ALL=5;
    reg clk=0, reset=1, host_valid=0;
    always #5 clk=~clk;
    reg [2:0] host_op=0;
    reg [7:0] host_tile=0;
    reg [10:0] host_addr=0;
    reg [63:0] host_data=0;
    wire host_ready, rsp_valid;
    wire [7:0] rsp_tile;
    wire [10:0] rsp_addr;
    wire [255:0] rsp_data;
    wire [CORES-1:0] allocated_mask, busy_mask, done_mask, error_mask, array_busy_mask;
    wire [CORES-1:0] dbg_raw_valid, dbg_local_cmd_valid, dbg_execute;
    wire [CORES*4-1:0] dbg_raw_pixel, dbg_phase;
    wire [CORES*8-1:0] dbg_raw_tile;
    wire [CORES*256-1:0] dbg_raw_data;
    autonomous_multicore #(.NUM_CORES(CORES),.RAW_OUTPUT(RAW_OUTPUT)) dut (.*);

    reg [31:0] activation [0:35];
    reg [31:0] weights [0:TILES*72-1];
    reg [255:0] expected_raw [0:TILES*16-1], expected_relu [0:TILES*16-1];
    reg [TILES*16-1:0] raw_seen, host_seen;
    reg [8*1024-1:0] inputs, outputs, filename;
    integer raw_file, host_file;
    integer job, tile, idx, packet, i;
    integer cycles, transactions, stalls, waits, broadcasts, packets, starts;
    integer allocs, releases, reads, executes, loads, updates, xreads, busy_ticks;
    integer n_updates [0:CORES-1];
    integer n_packets [0:TILES-1];
    integer mapping [0:TILES-1];
    integer reject_count=0;
    reg timing=0;

    task check;
        input ok;
        input [8*100-1:0] reason;
        begin
            if (ok !== 1'b1) begin
                $display("FAIL packed_perf_tb job=%0d cycle=%0d op=%0d tag=%0d addr=%0d %0s",
                         job,cycles,host_op,host_tile,host_addr,reason);
                $finish_and_return(1);
            end
        end
    endtask

    task tick;
        reg fire, reading;
        reg [33:0] inst;
        integer k, t, address, pos, owner, wr;
        begin
            @(posedge clk);
            fire = host_valid && host_ready;
            reading = fire && host_op == READ;
            if (timing) begin
                cycles = cycles+1;
                if (fire) begin
                    transactions = transactions+1;
                    t = host_tile-1;
                    case (host_op)
                        ALLOC: begin
                            allocs=allocs+1;
                            if (job==0) mapping[t]=dut.free_index;
                            check(dut.free_index==t%CORES && mapping[t]==dut.free_index,"core assignment changed");
                            n_updates[dut.free_index]=0;
                        end
                        WRITE: begin
                            check(job==0 && host_addr==1024+2*n_packets[t],"wrong packet order or warm write");
                            n_packets[t]=n_packets[t]+1;
                            packets=packets+1;
                        end
                        START: begin
                            check(broadcasts==36 && n_packets[t]==(job==0 ? 36 : 0),"incomplete payload");
                            starts=starts+1;
                        end
                        WRITE_ALL: begin
                            check(host_addr==broadcasts && broadcasts<36,"incorrect activation order");
                            broadcasts=broadcasts+1;
                        end
                        READ: reads=reads+1;
                        RELEASE: begin
                            check(n_updates[dut.owner_index]==144,"release before 144 updates");
                            releases=releases+1;
                        end
                        default: check(0,"unexpected host operation");
                    endcase
                end else if (host_valid) stalls=stalls+1;
                else waits=waits+1;
                wr=0;
                for (k=0;k<CORES;k=k+1) begin
                    inst=dut.core_inst[k*34 +: 34];
                    if (inst[19:18]==0) begin
                        wr=wr+1;
                        owner=dut.owner_tiles[k*8 +: 8]-1;
                        check(fire && allocated_mask[k] && !busy_mask[k] && !done_mask[k] &&
                              !dut.core_reset_q[k] && inst[17:7]==host_addr,"unexpected core write");
                        if (host_op==WRITE_ALL) begin
                            check(dut.core_data[k*64 +: 32]===activation[host_addr],"incorrect input pins");
                        end else begin
                            address=owner*72+host_addr-1024;
                            check(host_op==WRITE && owner+1==host_tile &&
                                  dut.core_data[k*64 +: 64]==={weights[address+1],weights[address]},
                                  "weight owner or packed data mismatch");
                        end
                    end
                    if (busy_mask[k]) busy_ticks=busy_ticks+1;
                    if (dbg_execute[k]) executes=executes+1;
                    if (dbg_local_cmd_valid[k]) begin
                        inst=dut.local_inst[k*34 +: 34];
                        if (inst[19:18]==1) xreads=xreads+1;
                        if (inst[3] && inst[0]) loads=loads+1;
                        if (inst[6]) begin
                            check(inst[32:31]==0 && inst[30:20]==n_updates[k],"unordered accumulation");
                            n_updates[k]=n_updates[k]+1;
                            updates=updates+1;
                        end
                    end
                end
                check(wr==(fire && host_op==WRITE_ALL ? CORES : fire && host_op==WRITE ? 1 : 0),
                      "payload did not reach exactly its targets");
            end
            #1;
            check(error_mask===0 && rsp_valid===reading,"core fault or unexpected response");
            if (reading) begin
                pos=(host_tile-1)*16+host_addr-512;
                check(rsp_addr==host_addr && rsp_tile==host_tile && !host_seen[pos],"wrong or duplicate response");
                check((^rsp_data)!==1'bx && rsp_data===(RAW_OUTPUT ? expected_raw[pos] : expected_relu[pos]),
                      "host data mismatch");
                host_seen[pos]=1;
                $fdisplay(host_file,"%0d %0d %064h",rsp_tile,rsp_addr-512,rsp_data);
            end
            for (k=0;k<CORES;k=k+1) if (dbg_raw_valid[k]) begin
                t=dbg_raw_tile[k*8 +: 8]-1;
                pos=t*16+dbg_raw_pixel[k*4 +: 4];
                check(timing && t>=0 && t<TILES && mapping[t]==k && !raw_seen[pos],"bad raw tag or duplicate");
                check((^dbg_raw_data[k*256 +: 256])!==1'bx && dbg_raw_data[k*256 +: 256]===expected_raw[pos],
                      "raw convolution mismatch");
                raw_seen[pos]=1;
                $fdisplay(raw_file,"%0d %0d %064h",t+1,pos%16,dbg_raw_data[k*256 +: 256]);
            end
        end
    endtask

    task send;
        input [2:0] op;
        input integer tag;
        input integer addr;
        input [63:0] data;
        integer timeout;
        begin
            @(negedge clk);
            host_valid=1; host_op=op; host_tile=tag; host_addr=addr; host_data=data;
            #1;
            timeout=0;
            while (host_ready!==1'b1 && timeout<512) begin
                tick;
                timeout=timeout+1;
                @(negedge clk); #1;
            end
            check(host_ready===1'b1,"legal transaction timed out");
            tick;
            host_valid=0; host_data=0; host_addr=0;
        end
    endtask

    task reject;
        input [2:0] op;
        input integer tag;
        input integer addr;
        begin
            @(negedge clk);
            host_valid=1; host_op=op; host_tile=tag; host_addr=addr; host_data=~64'd0;
            #1;
            check(host_ready===1'b0,"illegal command accepted");
            tick;
            host_valid=0; reject_count=reject_count+1;
        end
    endtask

    task launch;
        input integer n;
        integer p;
        begin
            if (job==0) for (p=0;p<36;p=p+1)
                send(WRITE,n+1,1024+2*p,{weights[n*72+2*p+1],weights[n*72+2*p]});
            send(START,n+1,0,0);
        end
    endtask

    initial begin
        check((CORES==4 || CORES==8) && TILES>=CORES,"invalid core count");
        check(TILES==4 || TILES==8 || TILES==64,"unsupported tile count");
        check($value$plusargs("INPUTS=%s",inputs) && $value$plusargs("OUTPUTS=%s",outputs),"missing directories");
        $sformat(filename,"%0s/weight.hex",inputs);
        $readmemh(filename,weights);
        for (i=0;i<72*TILES;i=i+1) check((^weights[i])!==1'bx,"unknown weight");
        repeat (3) tick;
        @(negedge clk); reset=0; tick;
        for (job=0; job<2; job=job+1) begin
            $sformat(filename,"%0s/%0d/input.hex",inputs,job); $readmemh(filename,activation);
            $sformat(filename,"%0s/%0d/raw.hex",inputs,job); $readmemh(filename,expected_raw);
            $sformat(filename,"%0s/%0d/relu.hex",inputs,job); $readmemh(filename,expected_relu);
            $sformat(filename,"%0s/%0d/raw_readback.txt",outputs,job); raw_file=$fopen(filename,"w");
            $sformat(filename,"%0s/%0d/host_readback.txt",outputs,job); host_file=$fopen(filename,"w");
            check(raw_file && host_file,"readback file open failed");
            for (i=0;i<36;i=i+1) check((^activation[i])!==1'bx,"unknown activation");
            for (i=0;i<TILES;i=i+1) n_packets[i]=0;
            cycles=0; transactions=0; stalls=0; waits=0; broadcasts=0; packets=0; starts=0;
            allocs=0; releases=0; reads=0; executes=0; loads=0; updates=0; xreads=0; busy_ticks=0;
            raw_seen=0; host_seen=0;
            timing=1;
            for (i=0;i<CORES;i=i+1) send(ALLOC,i+1,0,0);
            for (i=0;i<36;i=i+1) send(WRITE_ALL,0,i,activation[i]);
            for (i=0;i<CORES;i=i+1) launch(i);
            for (tile=0;tile<TILES;tile=tile+1) begin
                while (!done_mask[tile%CORES]) tick;
                for (idx=0;idx<16;idx=idx+1) send(READ,tile+1,512+idx,0);
                send(RELEASE,tile+1,0,0);
                if (tile+CORES<TILES) begin
                    send(ALLOC,tile+CORES+1,0,0);
                    launch(tile+CORES);
                end
            end
            tick;
            timing=0;
            $fclose(raw_file); $fclose(host_file);
            check(allocated_mask===0 && busy_mask===0 && array_busy_mask===0,"cores not drained");
            check((&raw_seen) && (&host_seen),"incomplete results");
            check(allocs==TILES && releases==TILES && starts==TILES && reads==TILES*16,"lifecycle mismatch");
            check(broadcasts==36 && packets==(job==0 ? 36*TILES : 0),"host traffic mismatch");
            check(executes==144*TILES && updates==executes && xreads==216*TILES && loads==72*TILES &&
                  busy_ticks==234*TILES && transactions+stalls+waits==cycles,"incomplete local work");
            $display("PACKED_RESULT job=%0d tiles=%0d cycles=%0d transactions=%0d stalls=%0d waits=%0d inputs=%0d packets=%0d reads=%0d executes=%0d updates=%0d loads=%0d xreads=%0d busy=%0d raw_output=%0d",job,TILES,cycles,transactions,stalls,waits,broadcasts,packets,reads,executes,updates,loads,xreads,busy_ticks,RAW_OUTPUT);
        end

        // Untimed. Reallocated core 0 holds tag 1, never tag 2 despite slot aliasing.
        reject(ALLOC,0,0);
        reject(ALLOC,65,0);
        send(ALLOC,2,0,0); tick;
        reject(START,2,0);
        reject(WRITE,2,1025);
        reject(WRITE,2,1096);
        reject(WRITE,2,1026);
        send(WRITE,2,1024,64'h0123);
        reject(START,2,0);
        reject(WRITE,2,1024);
        @(negedge clk); reset=1; tick;
        @(negedge clk); reset=0; tick;
        send(ALLOC,1,0,0); tick;
        for (i=0;i<36;i=i+1) send(WRITE_ALL,0,i,activation[i]);
        reject(START,1,0);
        for (packet=0;packet<36;packet=packet+1)
            send(WRITE,1,1024+2*packet,{weights[2*packet+1],weights[2*packet]});
        send(WRITE,1,1024,64'hdead);
        reject(START,1,0);
        $display("PASS packed_perf_tb rejected=%0d",reject_count);
        $finish;
    end

    initial begin
        #2000000;
        $display("FAIL packed_perf_tb watchdog");
        $finish_and_return(1);
    end
endmodule
`default_nettype wire
