`timescale 1ns/1ps
// Part6 Alpha2: non-invasive cycle profiler. Compiled as a SECOND top-level
// module next to core_tb (baseline Part3_TB/core_tb.v or tb/core_tb_pipelined.v);
// it only reads core_tb signals through hierarchical references, so neither TB
// is modified. Plain Verilog-2001.
//
// Sampling: at every rising edge it looks at inst_q / reset as the core sees
// them during the cycle that this edge closes (the TB updates its *_q registers
// with non-blocking assignments, so the old values are visible here).
//
// Two views of the stage-1..5 window (from time 0 until the TB sets c_kij_done):
//  (a) exclusive buckets, one per cycle, priority
//      reset > s34 (activation l0_wr or execute) > s5 (ofifo_rd) >
//      s2 (weight l0_wr or load) > s1 (xmem write) > wait > idle
//      where "wait" = no instruction bit set while an issued execute has not
//      yet been popped from the OFIFO, and "idle" = no instruction bit and
//      nothing in flight (template intermissions, gaps).
//  (b) op counts over the whole run until stage 7 is done (a cycle can carry
//      several ops; the last pop executes on the edge that closes the stage
//      1..5 window, so it is counted here) and the number of cycles in which
//      ops of two or more of stages 1/2/3-4/5 overlap. pmem_store = psum SRAM
//      writes that are not OFIFO pops (stage 6/7 store-backs).
//      first_exec / last_pop are core_tb.cycles values (+-1 sampling phase).
// MAC activity: every PE of the 8x8 array (same course_ws_pe in both designs)
// performs a MAC at an edge where step && !clear && act_valid_in && psum_valid_in.
// The stage 6/7/raw-check/read-back windows are the TB's own c_* markers.
module stage_profiler;
    integer b_reset, b_s1, b_s2, b_s34, b_s5, b_wait, b_idle, n_cyc;
    integer o_xw_act, o_xw_w, o_l0w_w, o_load, o_l0w_act, o_exec, o_pop, o_pmem_wr_other;
    integer o_overlap, outstanding, mac_s15, mac_total, fired, lane;
    integer first_exec, last_pop;
    reg done15, reported;

    wire [33:0] iq = core_tb.inst_q;
    wire rst = core_tb.reset;
    wire xw     = !iq[19] && !iq[18];
    wire xr     = !iq[19] &&  iq[18];
    wire a10    = iq[17];
    wire l0w    = iq[2];
    wire exe    = iq[1];
    wire ld     = iq[0];
    wire pop    = iq[6];
    wire pw     = !iq[32] && !iq[31];

    // 64 MAC-enable bits, one per PE.
    wire [63:0] mac;
    genvar r, c;
    generate
        for (r=0; r<8; r=r+1) begin: pr
            for (c=0; c<8; c=c+1) begin: pc
                assign mac[8*r+c] =
                    core_tb.core_instance.u_corelet.u_array.rows[r].cols[c].pe.step &&
                    !core_tb.core_instance.u_corelet.u_array.rows[r].cols[c].pe.clear &&
                    core_tb.core_instance.u_corelet.u_array.rows[r].cols[c].pe.act_valid_in &&
                    core_tb.core_instance.u_corelet.u_array.rows[r].cols[c].pe.psum_valid_in;
            end
        end
    endgenerate

    initial begin
        b_reset=0; b_s1=0; b_s2=0; b_s34=0; b_s5=0; b_wait=0; b_idle=0; n_cyc=0;
        o_xw_act=0; o_xw_w=0; o_l0w_w=0; o_load=0; o_l0w_act=0; o_exec=0; o_pop=0; o_pmem_wr_other=0;
        o_overlap=0; outstanding=0; mac_s15=0; mac_total=0; done15=0; reported=0;
        first_exec=-1; last_pop=-1;
    end

    always @(posedge core_tb.clk) begin : sample
        integer stages;
        fired = 0;
        for (lane=0; lane<64; lane=lane+1) if (mac[lane] === 1'b1) fired = fired + 1;
        if (!reported) mac_total = mac_total + fired;
        if (rst === 1'b0 && !reported) begin
            stages = 0;
            if (xw) stages = stages + 1;
            if ((l0w && xr && a10) || ld) stages = stages + 1;
            if ((l0w && xr && !a10) || exe) stages = stages + 1;
            if (pop) stages = stages + 1;
            if (stages >= 2) o_overlap = o_overlap + 1;
            if (xw && !a10) o_xw_act = o_xw_act + 1;
            if (xw && a10) o_xw_w = o_xw_w + 1;
            if (l0w && xr && a10) o_l0w_w = o_l0w_w + 1;
            if (ld) o_load = o_load + 1;
            if (l0w && xr && !a10) o_l0w_act = o_l0w_act + 1;
            if (exe) begin
                o_exec = o_exec + 1;
                if (first_exec < 0) first_exec = core_tb.cycles;
            end
            if (pop) begin o_pop = o_pop + 1; last_pop = core_tb.cycles; end
            if (pw && !pop) o_pmem_wr_other = o_pmem_wr_other + 1;
        end
        if (!done15 && core_tb.c_kij_done === 32'bx) begin
            n_cyc = n_cyc + 1;
            mac_s15 = mac_s15 + fired;
            if (rst !== 1'b0) b_reset = b_reset + 1;
            else begin
                if ((l0w && !a10) || exe) b_s34 = b_s34 + 1;
                else if (pop) b_s5 = b_s5 + 1;
                else if ((l0w && a10) || ld) b_s2 = b_s2 + 1;
                else if (xw) b_s1 = b_s1 + 1;
                else if (outstanding > 0) b_wait = b_wait + 1;
                else b_idle = b_idle + 1;
                outstanding = outstanding + (exe ? 1 : 0) - (pop ? 1 : 0);
            end
        end
    end

    // Report on the second edge after the TB has finished stage 7, so the edge
    // that closes the stage-7 window (last store-back) has been sampled.
    always @(posedge core_tb.clk) begin
        if (!reported && core_tb.c_relu_done !== 32'bx && core_tb.cycles > core_tb.c_relu_done + 1) begin
            reported = 1;
            $display("PROFILE_S15 cycles=%0d reset=%0d s1_l1_write=%0d s2_kernel=%0d s34_act_exec=%0d s5_ofifo_to_psum=%0d wait_array=%0d idle=%0d",
                     n_cyc, b_reset, b_s1, b_s2, b_s34, b_s5, b_wait, b_idle);
            $display("PROFILE_OPS xmem_write_act=%0d xmem_write_weight=%0d l0_write_weight=%0d load=%0d l0_write_act=%0d execute=%0d ofifo_pop=%0d pmem_store=%0d overlap_cycles=%0d first_exec_cycle=%0d last_pop_cycle=%0d",
                     o_xw_act, o_xw_w, o_l0w_w, o_load, o_l0w_act, o_exec, o_pop, o_pmem_wr_other, o_overlap, first_exec, last_pop);
            $display("PROFILE_MAC mac_stages1to5=%0d mac_total=%0d pe_count=64",
                     mac_s15, mac_total);
        end
    end
endmodule
