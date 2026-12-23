`timescale 1ns/1ps
`default_nettype none
`ifdef VERILATOR
`define STOP_WITH_ERROR $fatal(1)
`else
`define STOP_WITH_ERROR $finish_and_return(1)
`endif

// Eight cores behind PORTS independent copies of the packed_weights wrapper.
// The RTL is unchanged. Tile t belongs to port t % PORTS, and every port
// follows the protocol and the scheduling policy of packed_perf_tb.v.
// Job 0 loads every weight, job 1 reuses them. Both reload the input.
module port_driver #(
    parameter PORTS = 2,
    parameter PORT = 0,
    parameter CORES = 4,
    parameter MAX_TILES = 64
) (
    input  wire clk,
    input  wire reset,
    input  wire [1:0] go,
    output reg  [1:0] finished,
    output reg  timing
);
    localparam [2:0] ALLOC=0, WRITE=1, START=2, READ=3, RELEASE=4, WRITE_ALL=5;
    reg host_valid=0;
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
    autonomous_multicore #(.NUM_CORES(CORES),.RAW_OUTPUT(0)) dut (.*);

    reg [31:0] activation [0:35];
    reg [31:0] weights [0:MAX_TILES*72-1];
    reg [255:0] expected_raw [0:MAX_TILES*16-1];
    reg [255:0] expected_relu [0:MAX_TILES*16-1];
    reg [MAX_TILES*16-1:0] raw_seen, host_seen;
    reg [8*1024-1:0] inputs, filename;
    integer total, mine, job, i, j, p, idx, starts, first_start, last_start;
    integer cycles, transactions, stalls, waits, executes, raw_checks, host_checks;

    // The weight store keeps one copy per slot (tag-1)/4. Clusters below four
    // cores skip tags, so that a tile finds its own slot again in job 1.
    function integer tag_of;
        input integer n;
        tag_of = (CORES >= 4) ? n+1 : 4*(n/CORES) + n%CORES + 1;
    endfunction
    function integer tile_of;
        input integer tag;
        tile_of = ((CORES >= 4) ? tag-1 : ((tag-1)/4)*CORES + (tag-1)%4)*PORTS + PORT;
    endfunction

    task check;
        input ok;
        input [8*40-1:0] reason;
        if (ok !== 1'b1) begin
            $display("FAIL multiport_tb port=%0d job=%0d cycle=%0d %0s",PORT,job,cycles,reason);
            `STOP_WITH_ERROR;
        end
    endtask

    task tick;
        reg fire, reading;
        integer k, pos;
        begin
            @(posedge clk);
            fire = host_valid && host_ready;
            reading = fire && host_op == READ;
            if (timing) begin
                cycles = cycles+1;
                if (fire) begin
                    transactions = transactions+1;
                    if (host_op == START) begin
                        starts = starts+1;
                        if (starts == 1) first_start = cycles;
                        if (starts == CORES) last_start = cycles;
                    end
                end else if (host_valid) stalls = stalls+1;
                else waits = waits+1;
                for (k=0;k<CORES;k=k+1) if (dbg_execute[k]) executes = executes+1;
            end
            #1;
            check(error_mask === 0 && rsp_valid === reading,"core fault or unexpected response");
            if (reading) begin
                pos = tile_of(host_tile)*16 + host_addr-512;
                check(rsp_addr == host_addr && rsp_tile == host_tile && !host_seen[pos] &&
                      rsp_data === expected_relu[pos],"host result mismatch");
                host_seen[pos] = 1;
                host_checks = host_checks+8;
            end
            for (k=0;k<CORES;k=k+1) if (dbg_raw_valid[k]) begin
                pos = tile_of(dbg_raw_tile[k*8 +: 8])*16 + dbg_raw_pixel[k*4 +: 4];
                check(timing && !raw_seen[pos] && dbg_raw_data[k*256 +: 256] === expected_raw[pos],
                      "raw convolution mismatch");
                raw_seen[pos] = 1;
                raw_checks = raw_checks+8;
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
            timeout = 0;
            while (host_ready !== 1'b1 && timeout < 512) begin
                tick;
                timeout = timeout+1;
                @(negedge clk); #1;
            end
            check(host_ready,"legal transaction timed out");
            tick;
            host_valid=0; host_data=0; host_addr=0;
        end
    endtask

    task launch;
        input integer n;
        integer base;
        begin
            base = (n*PORTS+PORT)*72;
            if (job == 0) for (p=0;p<36;p=p+1)
                send(WRITE,tag_of(n),1024+2*p,{weights[base+2*p+1],weights[base+2*p]});
            send(START,tag_of(n),0,0);
        end
    endtask

    initial begin
        finished=0; timing=0; raw_checks=0; host_checks=0; job=0; cycles=0;
        check($value$plusargs("INPUTS=%s",inputs) && $value$plusargs("TILES=%d",total),"missing arguments");
        check(total <= MAX_TILES && total >= PORTS*CORES,"unsupported tile count");
        mine = total/PORTS;
        $sformat(filename,"%0s/weight.hex",inputs);
        $readmemh(filename,weights,0,total*72-1);
        while (reset) @(negedge clk);
        tick;
        for (job=0;job<2;job=job+1) begin
            $sformat(filename,"%0s/%0d/input.hex",inputs,job); $readmemh(filename,activation);
            $sformat(filename,"%0s/%0d/raw.hex",inputs,job); $readmemh(filename,expected_raw,0,total*16-1);
            $sformat(filename,"%0s/%0d/relu.hex",inputs,job); $readmemh(filename,expected_relu,0,total*16-1);
            while (go <= job) tick;
            cycles=0; transactions=0; stalls=0; waits=0; executes=0; starts=0;
            raw_seen=0; host_seen=0;
            timing=1;
            for (i=0;i<CORES;i=i+1) send(ALLOC,tag_of(i),0,0);
            for (i=0;i<36;i=i+1) send(WRITE_ALL,0,i,{32'd0,activation[i]});
            for (i=0;i<CORES;i=i+1) launch(i);
            for (j=0;j<mine;j=j+1) begin
                while (!done_mask[j%CORES]) tick;
                for (idx=0;idx<16;idx=idx+1) send(READ,tag_of(j),512+idx,0);
                send(RELEASE,tag_of(j),0,0);
                if (j+CORES < mine) begin
                    send(ALLOC,tag_of(j+CORES),0,0);
                    launch(j+CORES);
                end
            end
            tick;
            timing=0;
            check(allocated_mask === 0 && busy_mask === 0 && array_busy_mask === 0,"cores not drained");
            check(executes == 144*mine,"incomplete local work");
            $display("PORT_RESULT port=%0d job=%0d cycles=%0d transactions=%0d stalls=%0d waits=%0d first_start=%0d last_start=%0d",
                     PORT,job,cycles,transactions,stalls,waits,first_start,last_start);
            finished = job+1;
        end
        check(raw_checks == 2*mine*128 && host_checks == 2*mine*128,"missing comparisons");
        $display("PORT_CHECKS port=%0d raw=%0d host=%0d",PORT,raw_checks,host_checks);
    end
endmodule

module multiport_tb #(
    parameter PORTS = 2
);
    localparam CORES = 8/PORTS;
    reg clk=0, reset=1;
    always #5 clk=~clk;
    reg [1:0] go=0;
    wire [2*PORTS-1:0] finished;
    wire [PORTS-1:0] active;
    integer total=0;
    genvar g;
    generate for (g=0;g<PORTS;g=g+1) begin : g_port
        port_driver #(.PORTS(PORTS),.PORT(g),.CORES(CORES)) driver (
            .clk(clk),.reset(reset),.go(go),.finished(finished[2*g +: 2]),.timing(active[g]));
    end endgenerate
    always @(posedge clk) if (|active) total = total+1;
    initial begin
        repeat (3) @(posedge clk);
        @(negedge clk); reset=0;
        repeat (2) @(posedge clk);
        #2 go=1;
        wait (finished == {PORTS{2'd1}});
        #1 $display("TOTAL job=0 ports=%0d cycles=%0d",PORTS,total);
        @(posedge clk);
        #2 total=0; go=2;
        wait (finished == {PORTS{2'd2}});
        #1 $display("TOTAL job=1 ports=%0d cycles=%0d",PORTS,total);
        #1 $display("PASS multiport_tb");
        $finish;
    end
    initial begin
        #4000000;
        $display("FAIL multiport_tb watchdog");
        `STOP_WITH_ERROR;
    end
endmodule
`default_nettype wire
