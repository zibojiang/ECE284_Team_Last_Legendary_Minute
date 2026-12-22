`timescale 1ns/1ps
`default_nettype none
// Same DUT throughout a sequence of jobs, including active-core changes.
module unified_tb;
    reg clk=0, reset=1, valid=0;
    always #5 clk = ~clk;
    reg [2:0] op=0;
    reg [7:0] tag=0;
    reg [10:0] addr=0;
    reg [31:0] data=0;
    wire ready, response;
    wire [7:0] rtag;
    wire [3:0] rrow;
    wire [255:0] result;
    wire [3:0] owned,busy,done,fault,execs,loads,updates,raw_valid;
    wire [31:0] tags;
    wire [15:0] raw_row;
    wire [1023:0] raw_data;
    unified_cluster dut(
        .clk(clk),.reset(reset),.host_valid(valid),.host_op(op),.host_tile(tag),
        .host_addr(addr),.host_data(data),.host_ready(ready),
        .rsp_valid(response),.rsp_tag(rtag),.rsp_row(rrow),.rsp_data(result),
        .owned(owned),.busy(busy),.done(done),.fault(fault),.execute(execs),
        .load(loads),.update(updates),.raw_valid(raw_valid),.tags(tags),
        .raw_row(raw_row),.raw_data(raw_data));

    reg [31:0] x [0:1023], w [0:8191], bias [0:511];
    reg [255:0] raw [0:1023], expected [0:1023];
    reg seen [0:1023];
    reg [8191:0] root, file_path;
    integer mode, cores, tiles, taps, nx, nw, total, first, last, limit;
    integer gap, period, offset, varying, corrupt, protocol;
    integer cycles, issued, stalls, waits, port_wait, nraw, nread, nload, nexec, nupdate, active;
    integer lost_open;
    integer raw_file, host_file, checks=0;
    reg measuring=0;

    task tick;
        integer k, index;
        reg want;
        begin
            @(posedge clk);
            want = valid && ready && op == 3;
            if (measuring) begin
                if (issued < total && !valid && (cycles+offset)%(4*period)<period)
                    lost_open=lost_open+1;
                cycles = cycles + 1;
                if (cycles > 500000) $fatal(1,"job timeout");
                if ((^{busy,execs,loads,updates,done,owned,ready}) === 1'bx)
                    $fatal(1,"unknown status");
                for (k=0;k<4;k=k+1) begin
                    if (k>=cores && (owned[k] || busy[k])) $fatal(1,"inactive core used");
                    if (busy[k]) active = active+1;
                    if (execs[k]) nexec = nexec+1;
                    if (loads[k]) nload = nload+1;
                    if (updates[k]) nupdate = nupdate+1;
                end
            end
            #1;
            if (fault !== 0 || (^raw_valid) === 1'bx) $fatal(1,"tile failure %h",fault);
            if (response !== want) $fatal(1,"response timing");
            for (k=0;k<4;k=k+1) if (raw_valid[k]) begin
                index = (tags[8*k+:8]-1)*16 + raw_row[4*k+:4];
                if (!measuring || (^index) === 1'bx || index<0 || index>=tiles*16 ||
                    seen[index] !== 0 || (^raw[index]) === 1'bx ||
                    raw_data[k*256+:256] !== raw[index])
                    $fatal(1,"raw mismatch mode=%0d index=%0d",mode,index);
                seen[index]=1;
                nraw=nraw+1;
                $fdisplay(raw_file,"%0d %0d %064h",1+index/16,index%16,raw_data[k*256+:256]);
            end
        end
    endtask

    task send;
        input integer code, tile, address;
        input [31:0] value;
        begin
            // host_ready is an independent combinational decode in unified_cluster.
            op=code; tag=tile+1; addr=address; data=value; valid=0;
            #1;
            while (ready !== 1'b1 || (cycles+offset)%(4*period)>=period) begin
                if (ready !== 1'b1) stalls=stalls+1;
                else port_wait=port_wait+1;
                tick;
            end
            valid=1;
            #1;
            tick;
            issued=issued+1;
            valid=0;
            if (code==3) begin
                if (rtag!==tag || rrow!==addr[3:0] || (^result)===1'bx ||
                    result!==expected[tile*16+address-512])
                    $fatal(1,"host mismatch mode=%0d tile=%0d addr=%0d",mode,tile,address);
                nread=nread+1;
                $fdisplay(host_file,"%0d %0d %064h",rtag,rrow,result);
            end
        end
    endtask

    // Standalone acceptance probes, excluded from every timed job.
    task probe;
        input integer code, id, address, value, accept;
        begin
            valid=1; op=code; tag=id; addr=address; data=value;
            #1;
            if (ready!==accept[0]) $fatal(1,"request acceptance op=%0d",code);
            if (!accept) checks=checks+1;
            tick;
            valid=0;
        end
    endtask

    task start_block;
        input integer tile;
        integer i;
        begin
            for (i=0;i<nw;i=i+1) send(1,tile,1024+i,w[tile*nw+i]);
            if (mode!=0)
                for (i=0;i<8;i=i+1) send(1,tile,1024+nw+i,bias[8*tile+i]);
            send(2,tile,0,0);
        end
    endtask

    task run_job;
        integer i, j, full, shift;
        begin
            taps = mode==0 ? 9 : mode==1 ? 16 : 64;
            nx = mode==0 ? 36 : taps*16;
            nw = taps*8;
            full = mode==2 ? 16 : 64;
            tiles = limit==0 ? full : limit;
            if (tiles>full || tiles<cores || tiles%cores!=0) $fatal(1,"bad tile count");
            total = nx+tiles*(nw+19+(mode==0 ? 0 : 8));
            $sformat(file_path,"%0s/%0d/input.hex",root,mode);
            $readmemh(file_path,x,0,nx-1);
            $sformat(file_path,"%0s/%0d/weight.hex",root,mode);
            $readmemh(file_path,w,0,nw*full-1);
            if (mode!=0) begin
                $sformat(file_path,"%0s/%0d/bias.hex",root,mode);
                $readmemh(file_path,bias,0,8*full-1);
            end
            $sformat(file_path,"%0s/%0d/raw.hex",root,mode);
            $readmemh(file_path,raw,0,full*16-1);
            $sformat(file_path,"%0s/%0d/host.hex",root,mode);
            $readmemh(file_path,expected,0,full*16-1);
            if (corrupt==1) raw[0]=raw[0]^1;
            if (corrupt==2) expected[0]=expected[0]^1;
            $sformat(file_path,"raw%0d.txt",mode);
            raw_file=$fopen(file_path,"w");
            $sformat(file_path,"host%0d.txt",mode);
            host_file=$fopen(file_path,"w");
            if (!raw_file || !host_file) $fatal(1,"open results");
            for (i=0;i<tiles*16;i=i+1) seen[i]=0;
            lost_open=0; cycles=0; issued=0; stalls=0; waits=0; port_wait=0; nraw=0; nread=0;
            nload=0; nexec=0; nupdate=0; active=0;
            // All input transfers, constants, tags, waits and final drain count.
            measuring=1;
            for (i=0;i<cores;i=i+1) send(0,i,i,mode);
            for (i=0;i<nx;i=i+1) send(5,0,i,x[i]);
            for (i=0;i<cores;i=i+1) start_block(i);
            for (i=0;i<tiles;i=i+1) begin
                shift=i%cores;
                while (done[shift]!==1'b1) begin waits=waits+1; tick; end
                for (j=0;j<16;j=j+1) send(3,i,512+j,0);
                send(4,i,0,0);
                if (i+cores<tiles) begin
                    send(0,i+cores,shift,mode+4);
                    start_block(i+cores);
                end
            end
            tick;
            measuring=0;
            $fclose(raw_file);
            $fclose(host_file);
            if (owned!==0 || done!==0 || busy!==0 || nraw!=tiles*16 || nread!=tiles*16 ||
                nexec!=tiles*taps*16 || nupdate!=nexec || nload!=tiles*nw ||
                issued!=total ||
                cycles!=issued+port_wait+waits+stalls+1)
                $fatal(1,"protocol counts mode=%0d cycles=%0d issued=%0d",mode,cycles,issued);
            $display("JOB mode=%0d cores=%0d tiles=%0d cycles=%0d issued=%0d lost_open=%0d port_wait=%0d waits=%0d stalls=%0d active=%0d execute=%0d updates=%0d loads=%0d raw=%0d host=%0d",
                     mode,cores,tiles,cycles,issued,lost_open,port_wait,waits,stalls,active,nexec,nupdate,nload,nraw,nread);
        end
    endtask

    initial begin
        if (!$value$plusargs("DATA=%s",root)) $fatal(1,"missing data");
        if (!$value$plusargs("FIRST=%d",first)) first=0;
        if (!$value$plusargs("LAST=%d",last)) last=2;
        if (!$value$plusargs("CORES=%d",cores)) cores=4;
        if (!$value$plusargs("LIMIT=%d",limit)) limit=0;
        if (!$value$plusargs("GAP=%d",gap)) gap=0;
        if (!$value$plusargs("PERIOD=%d",period)) period=1;
        if (!$value$plusargs("OFFSET=%d",offset)) offset=0;
        if (!$value$plusargs("VARY=%d",varying)) varying=0;
        if (!$value$plusargs("CORRUPT=%d",corrupt)) corrupt=0;
        if (!$value$plusargs("PROBE=%d",protocol)) protocol=0;
        if (first<0 || last>2 || first>last || gap<0 || gap>16 || period<1 ||
            period>16384 || offset<0 || offset>=period || (cores!=1 && cores!=2 && cores!=4))
            $fatal(1,"invalid configuration");
        repeat(3) tick;
        reset=0;
        tick;
        if (protocol) begin
            probe(0,1,0,5,0); // no resident input
            probe(0,1,0,3,0); // unsupported mode
            probe(0,1,0,1,1);
            probe(0,1,1,1,0); // duplicate tag
            probe(5,1,1,0,0); // wrong input order
            probe(2,1,0,0,0); // incomplete load
            probe(1,1,1024,0,0);
            probe(3,1,512,0,0);
            probe(4,1,0,0,0);
            probe(0,2,1,2,0); // mixed modes must not share an input broadcast
            probe(5,1,0,0,1);
            probe(0,2,1,1,0); // late join would leave input counters out of sync
            probe(5,1,1,0,1); // original request still progresses
            reset=1; tick; reset=0; tick;
        end
        for (mode=first;mode<=last;mode=mode+1) begin
            if (varying) cores=mode==0 ? 1 : mode==1 ? 2 : 4;
            if (protocol && mode>first) probe(0,1,0,mode+4,0);
            run_job;
        end
        $display("PASS unified rejected=%0d",checks);
        $finish;
    end
endmodule
`default_nettype wire
