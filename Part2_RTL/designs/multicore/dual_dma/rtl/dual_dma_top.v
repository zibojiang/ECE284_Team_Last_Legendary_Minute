`timescale 1ns/1ps
`default_nettype none

// Two identical clusters, each between the two streams of its own AXI DMA, and
// one AXI4-Lite register block. Cluster 0 computes the first half of the output
// channels, cluster 1 the second half. Both start in the same cycle.
//
// Registers, 32 bits, byte offsets. Writes need all four strobes.
//   0x00 ID              ro  0x44444d41
//   0x04 CONFIG          ro  [7:0] cores per cluster, [15:8] clusters,
//                            [31:16] result rows per cluster
//   0x08 CONTROL         wo  [0] start, ignored while a cluster is busy
//                            [1] reset both clusters, forgets the weights
//   0x0c RESIDENT        rw  [0] reuse the weights, the stream has 18 beats
//   0x10 TILES           rw  [6:0] tiles per cluster
//   0x14 STATUS          ro  cluster 0 in [7:0], cluster 1 in [15:8]:
//                            [0] busy, [1] done, [7:4] error, see cluster_stream
//   0x18 RELEASE_CYCLES  ro  start to the last RELEASE of both clusters
//   0x1c OUTPUT_CYCLES   ro  start to the last output beat of both clusters
//   0x20, 0x24           ro  the same two counts for cluster 0
//   0x28, 0x2c           ro  the same two counts for cluster 1
//   0x30, 0x34           ro  cluster 0: cycles without the input beat that the
//                            next command needs, cycles with a refused output beat
//   0x38, 0x3c           ro  the same for cluster 1
//
// Clock edges are numbered from the edge on which the clusters take the start
// pulse (0). A count is the number of the edge that completes the event.
module dual_dma_top #(
    parameter CORES = 4,
    parameter INPUT_BEATS = 512,
    parameter RESULT_ROWS = 512
) (
    (* X_INTERFACE_INFO = "xilinx.com:signal:clock:1.0 aclk CLK" *)
    (* X_INTERFACE_PARAMETER = "ASSOCIATED_BUSIF s_axi:s0_axis:m0_axis:s1_axis:m1_axis, ASSOCIATED_RESET aresetn" *)
    input  wire        aclk,
    (* X_INTERFACE_INFO = "xilinx.com:signal:reset:1.0 aresetn RST" *)
    (* X_INTERFACE_PARAMETER = "POLARITY ACTIVE_LOW" *)
    input  wire        aresetn,

    input  wire [11:0] s_axi_awaddr,
    input  wire [2:0]  s_axi_awprot,
    input  wire        s_axi_awvalid,
    output wire        s_axi_awready,
    input  wire [31:0] s_axi_wdata,
    input  wire [3:0]  s_axi_wstrb,
    input  wire        s_axi_wvalid,
    output wire        s_axi_wready,
    output wire [1:0]  s_axi_bresp,
    output reg         s_axi_bvalid,
    input  wire        s_axi_bready,
    input  wire [11:0] s_axi_araddr,
    input  wire [2:0]  s_axi_arprot,
    input  wire        s_axi_arvalid,
    output wire        s_axi_arready,
    output reg  [31:0] s_axi_rdata,
    output wire [1:0]  s_axi_rresp,
    output reg         s_axi_rvalid,
    input  wire        s_axi_rready,

    input  wire [63:0] s0_axis_tdata,
    input  wire        s0_axis_tvalid,
    output wire        s0_axis_tready,
    input  wire        s0_axis_tlast,
    output wire [63:0] m0_axis_tdata,
    output wire [7:0]  m0_axis_tkeep,
    output wire        m0_axis_tvalid,
    input  wire        m0_axis_tready,
    output wire        m0_axis_tlast,

    input  wire [63:0] s1_axis_tdata,
    input  wire        s1_axis_tvalid,
    output wire        s1_axis_tready,
    input  wire        s1_axis_tlast,
    output wire [63:0] m1_axis_tdata,
    output wire [7:0]  m1_axis_tkeep,
    output wire        m1_axis_tvalid,
    input  wire        m1_axis_tready,
    output wire        m1_axis_tlast
);
    reg start, soft_reset, resident;
    reg [6:0] tiles;
    reg [1:0] cluster_reset;            // one register per cluster
    wire [1:0] busy, done, released, streamed, starved, blocked;
    wire [3:0] error0, error1;
    reg [31:0] elapsed;
    reg [31:0] release_all, output_all, release0, output0, release1, output1;
    reg [31:0] starved0, blocked0, starved1, blocked1;

    // ------------------------------------------------------------ registers
    // Ready pulses for one cycle after address and data are both present.
    reg write_ready, read_ready;
    wire [3:0] write_word = s_axi_awaddr[5:2];
    wire write_ok = write_ready && (&s_axi_wstrb) && (s_axi_awaddr[11:6] == 0);
    assign s_axi_awready = write_ready;
    assign s_axi_wready = write_ready;
    assign s_axi_arready = read_ready;
    assign s_axi_bresp = 2'b00;
    assign s_axi_rresp = 2'b00;

    always @(posedge aclk) begin
        if (!aresetn) begin
            write_ready <= 1'b0;
            read_ready <= 1'b0;
            s_axi_bvalid <= 1'b0;
            s_axi_rvalid <= 1'b0;
            start <= 1'b0;
            soft_reset <= 1'b0;
            resident <= 1'b0;
            tiles <= 7'd0;
        end else begin
            write_ready <= s_axi_awvalid && s_axi_wvalid && !write_ready && !s_axi_bvalid;
            if (write_ready)
                s_axi_bvalid <= 1'b1;
            else if (s_axi_bready)
                s_axi_bvalid <= 1'b0;

            start <= write_ok && write_word == 4'd2 && s_axi_wdata[0] && !(|busy);
            soft_reset <= write_ok && write_word == 4'd2 && s_axi_wdata[1];
            if (write_ok && write_word == 4'd3)
                resident <= s_axi_wdata[0];
            if (write_ok && write_word == 4'd4)
                tiles <= s_axi_wdata[6:0];

            read_ready <= s_axi_arvalid && !read_ready && !s_axi_rvalid;
            if (read_ready)
                s_axi_rvalid <= 1'b1;
            else if (s_axi_rready)
                s_axi_rvalid <= 1'b0;
        end
        if (read_ready) begin
            case (s_axi_araddr[11:2])
                10'd0: s_axi_rdata <= 32'h44444d41;
                10'd1: s_axi_rdata <= (RESULT_ROWS << 16) | (2 << 8) | CORES;
                10'd3: s_axi_rdata <= {31'd0, resident};
                10'd4: s_axi_rdata <= {25'd0, tiles};
                10'd5: s_axi_rdata <= {16'd0, error1, 2'b00, done[1], busy[1],
                                              error0, 2'b00, done[0], busy[0]};
                10'd6: s_axi_rdata <= release_all;
                10'd7: s_axi_rdata <= output_all;
                10'd8: s_axi_rdata <= release0;
                10'd9: s_axi_rdata <= output0;
                10'd10: s_axi_rdata <= release1;
                10'd11: s_axi_rdata <= output1;
                10'd12: s_axi_rdata <= starved0;
                10'd13: s_axi_rdata <= blocked0;
                10'd14: s_axi_rdata <= starved1;
                10'd15: s_axi_rdata <= blocked1;
                default: s_axi_rdata <= 32'd0;
            endcase
        end
    end

    // ------------------------------------------------------------- counters
    // elapsed holds n after edge n. released and streamed are high after the
    // edge that completes the event, so they capture exactly that number. The
    // later cluster overwrites the common registers.
    always @(posedge aclk) begin
        elapsed <= start ? 32'd0 : elapsed + 1'b1;
        if (!aresetn || start) begin
            release_all <= 0;
            output_all <= 0;
            release0 <= 0;
            output0 <= 0;
            release1 <= 0;
            output1 <= 0;
            starved0 <= 0;
            blocked0 <= 0;
            starved1 <= 0;
            blocked1 <= 0;
        end else begin
            if (|released) release_all <= elapsed;
            if (|streamed) output_all <= elapsed;
            if (released[0]) release0 <= elapsed;
            if (streamed[0]) output0 <= elapsed;
            if (released[1]) release1 <= elapsed;
            if (streamed[1]) output1 <= elapsed;
            if (starved[0]) starved0 <= starved0 + 1'b1;
            if (blocked[0]) blocked0 <= blocked0 + 1'b1;
            if (starved[1]) starved1 <= starved1 + 1'b1;
            if (blocked[1]) blocked1 <= blocked1 + 1'b1;
        end
        cluster_reset <= {2{!aresetn || soft_reset}};
    end

    // ------------------------------------------------------------- clusters
    assign m0_axis_tkeep = 8'hff;
    assign m1_axis_tkeep = 8'hff;
    cluster_stream #(.CORES(CORES), .INPUT_BEATS(INPUT_BEATS), .RESULT_ROWS(RESULT_ROWS)) cluster0 (
        .clk(aclk), .reset(cluster_reset[0]), .start(start), .resident(resident), .tiles(tiles),
        .busy(busy[0]), .done(done[0]), .error(error0),
        .released(released[0]), .streamed(streamed[0]),
        .starved(starved[0]), .blocked(blocked[0]),
        .s_axis_tdata(s0_axis_tdata), .s_axis_tvalid(s0_axis_tvalid),
        .s_axis_tready(s0_axis_tready), .s_axis_tlast(s0_axis_tlast),
        .m_axis_tdata(m0_axis_tdata), .m_axis_tvalid(m0_axis_tvalid),
        .m_axis_tready(m0_axis_tready), .m_axis_tlast(m0_axis_tlast)
    );
    cluster_stream #(.CORES(CORES), .INPUT_BEATS(INPUT_BEATS), .RESULT_ROWS(RESULT_ROWS)) cluster1 (
        .clk(aclk), .reset(cluster_reset[1]), .start(start), .resident(resident), .tiles(tiles),
        .busy(busy[1]), .done(done[1]), .error(error1),
        .released(released[1]), .streamed(streamed[1]),
        .starved(starved[1]), .blocked(blocked[1]),
        .s_axis_tdata(s1_axis_tdata), .s_axis_tvalid(s1_axis_tvalid),
        .s_axis_tready(s1_axis_tready), .s_axis_tlast(s1_axis_tlast),
        .m_axis_tdata(m1_axis_tdata), .m_axis_tvalid(m1_axis_tvalid),
        .m_axis_tready(m1_axis_tready), .m_axis_tlast(m1_axis_tlast)
    );
endmodule

`default_nettype wire
