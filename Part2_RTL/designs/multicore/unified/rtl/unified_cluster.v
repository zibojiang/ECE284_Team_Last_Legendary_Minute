`timescale 1ns/1ps
`default_nettype none
// Four physical 8x8 WS arrays, one 32-bit command port, 256-bit readback.
// ALLOC: addr=physical core, data[1:0]=mode, data[2]=retain last complete
// input on this core (only for another output tile of the same request).
// The host must use fresh allocations at every input change. Tags are 1..64.
module unified_cluster(
    input wire clk, reset, host_valid,
    input wire [2:0] host_op,
    input wire [7:0] host_tile,
    input wire [10:0] host_addr,
    input wire [31:0] host_data,
    output wire host_ready,
    output reg rsp_valid,
    output reg [7:0] rsp_tag,
    output reg [3:0] rsp_row,
    output wire [255:0] rsp_data,
    output wire [3:0] owned, busy, done, fault, execute, load, update, raw_valid,
    output wire [31:0] tags,
    output wire [15:0] raw_row,
    output wire [1023:0] raw_data
);
    localparam ALLOC=0, WRITE=1, START=2, READ=3, RELEASE=4, BCAST=5;
    reg [3:0] occupied, clear_q;
    reg [7:0] owner [0:3];
    reg [1:0] mode [0:3];
    reg [10:0] inputs [0:3];
    reg [9:0] payload [0:3];
    reg [1:0] reader;
    wire [3:0] hit, can_alloc, can_write, can_start, can_read, can_release;
    wire [3:0] drained, receiving, input_ok, incompatible;
    wire [1023:0] results;
    wire allow_bcast = (|receiving) && ((receiving & ~input_ok) == 0);
    assign owned = occupied;
    assign rsp_data = results[reader*256 +: 256];
    assign host_ready = !reset && (
        (host_op == ALLOC && |can_alloc) || (host_op == WRITE && |can_write) ||
        (host_op == START && |can_start) || (host_op == READ && |can_read) ||
        (host_op == RELEASE && |can_release) || (host_op == BCAST && allow_bcast));
    // Decode per-op accepts separately so release status cannot feed inst.
    wire grant = host_valid && !reset;
    wire bcast = grant && host_op == BCAST && allow_bcast;
    always @(posedge clk) begin
        rsp_valid <= grant && host_op == READ && |can_read;
        if (grant && host_op == READ && |can_read) begin
            reader <= {can_read[3] | can_read[2],can_read[3] | can_read[1]};
            rsp_tag <= host_tile;
            rsp_row <= host_addr[3:0];
        end
    end
    genvar k;
    generate for (k=0; k<4; k=k+1) begin : tiles
        wire [10:0] count_x = mode[k] == 0 ? 11'd36 : mode[k] == 1 ? 11'd256 : 11'd1024;
        wire [9:0] count_w = mode[k] == 0 ? 10'd72 : mode[k] == 1 ? 10'd128 : 10'd512;
        wire [9:0] count_all = count_w + (mode[k] == 0 ? 10'd0 : 10'd8);
        wire valid_input = inputs[k] == count_x;
        assign tags[k*8 +: 8] = owner[k];
        assign hit[k] = occupied[k] && owner[k] == host_tile;
        // A broadcast cohort closes at its first beat. Cores retaining
        // a complete input do not participate in another cohort's writes.
        assign receiving[k] = occupied[k] && !valid_input;
        assign incompatible[k] = receiving[k] &&
            (inputs[k] != 0 || mode[k] != host_data[1:0]);
        assign input_ok[k] = !clear_q[k] && inputs[k] == host_addr;
        assign can_alloc[k] = host_addr == k && !occupied[k] && !clear_q[k] &&
            !(|hit) && host_tile != 0 && host_tile <= 64 && host_data[1:0] != 3 &&
            (host_data[2] ? (valid_input && mode[k] == host_data[1:0]) : !(|incompatible));
        wire idle = hit[k] && !clear_q[k] && !busy[k];
        assign can_write[k] = idle && !done[k] && valid_input && payload[k] < count_all &&
                              host_addr == {1'b1,payload[k]};
        assign can_start[k] = idle && !done[k] && valid_input && payload[k] == count_all;
        assign can_read[k] = idle && done[k] && host_addr[10:4] == 7'd32;
        assign can_release[k] = idle && done[k] && drained[k] && !(rsp_valid && reader == k);
        wire alloc = grant && host_op == ALLOC && can_alloc[k];
        wire free_slot = grant && host_op == RELEASE && can_release[k];
        wire send = bcast && receiving[k];
        wire write = grant && host_op == WRITE && can_write[k];
        wire start = grant && host_op == START && can_start[k];
        wire read = grant && host_op == READ && can_read[k];
        always @(posedge clk) begin
            if (reset) begin
                occupied[k] <= 0; clear_q[k] <= 0; inputs[k] <= 0;
                payload[k] <= 0; owner[k] <= 0; mode[k] <= 0;
            end else begin
                clear_q[k] <= alloc || free_slot;
                if (alloc) begin
                    occupied[k] <= 1;
                    owner[k] <= host_tile;
                    mode[k] <= host_data[1:0];
                    payload[k] <= 0;
                    if (!host_data[2]) inputs[k] <= 0;
                end
                if (free_slot) occupied[k] <= 0;
                if (send) inputs[k] <= inputs[k] + 1'b1;
                if (write) payload[k] <= payload[k] + 1'b1;
            end
        end
        unified_tile tile(
            .clk(clk), .reset(reset || clear_q[k]), .mode(mode[k]),
            .write_mem(send || (write && payload[k] < count_w)),
            .write_const(write && payload[k] >= count_w),
            .start(start), .read_result(read), .addr(host_addr), .data(host_data),
            .result(results[k*256 +: 256]), .busy(busy[k]), .done(done[k]),
            .fault(fault[k]), .drained(drained[k]), .execute(execute[k]),
            .load(load[k]), .update(update[k]), .raw_valid(raw_valid[k]),
            .raw_row(raw_row[k*4 +: 4]), .raw_data(raw_data[k*256 +: 256])
        );
    end endgenerate
endmodule
`default_nettype wire
