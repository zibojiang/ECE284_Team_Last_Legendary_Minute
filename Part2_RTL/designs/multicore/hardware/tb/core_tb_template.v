// Created by prof. Mingu Kang @VVIP Lab in UCSD ECE department
// Please do not spread this code without permission
`timescale 1ns/1ps
`default_nettype none

// Completed from the user-supplied template without the older scheduling tasks.
// Preserves one-case initial flow, manual clock, *_q registers, and nine kernel passes.
// Uses 32-bit psums and the existing core's SFU, writeback, and status interfaces.
// Each vvp process runs one case; the Python runner executes the seven cases.
// SRAM-to-L0 and PMEM-to-SFU transfers use three serial cycles for readability.
module core_tb;
parameter bw = 4;          // Activation/weight element width.
parameter psum_bw = 32;    // Matches the existing RTL; the template used 16 bits.
parameter len_kij = 9;     // Number of 3x3 kernel positions.
parameter len_onij = 16;   // Number of 4x4 output positions.
parameter col = 8;         // Output-channel count.
parameter row = 8;         // Input-channel count.
parameter len_nij = 36;    // Number of padded 6x6 input positions.
localparam RESULT_BASE = 512;

reg clk = 0;
reg reset = 1;             // Active-high reset; SRAM contents persist.
wire [33:0] inst_q;
reg [1:0] inst_w = 0, inst_w_q = 0; // Retained template variables; not connected to DUT controls.
reg [bw*row-1:0] D_xmem = 0, D_xmem_q = 0; // Eight packed 4-bit lanes.
// CEN=0 enables access; WEN=0 writes and WEN=1 reads. Addresses are word indices.
reg CEN_xmem = 1, WEN_xmem = 1;
reg [10:0] A_xmem = 0;
reg CEN_xmem_q = 1, WEN_xmem_q = 1;
reg [10:0] A_xmem_q = 0;
reg CEN_pmem = 1, WEN_pmem = 1;
reg [10:0] A_pmem = 0;
reg CEN_pmem_q = 1, WEN_pmem_q = 1;
reg [10:0] A_pmem_q = 0;
reg ofifo_rd = 0, ofifo_rd_q = 0; // Pop one complete output vector.
reg ififo_wr = 0, ififo_rd = 0;   // IFIFO is unused in this project.
reg ififo_wr_q = 0, ififo_rd_q = 0;
reg l0_rd = 0, l0_wr = 0;         // L0 pop/push requests.
reg l0_rd_q = 0, l0_wr_q = 0;
reg execute = 0, load = 0;        // Array execution/weight loading.
reg execute_q = 0, load_q = 0;
reg acc = 0, acc_q = 0;          // SFU accumulation request.
reg acc_clear = 0, acc_clear_q = 0;
reg sfu_relu = 0, sfu_relu_q = 0;
reg [1:0] pmem_write_sel = 0, pmem_write_sel_q = 0; // 0=OFIFO, 1=accumulator, 2=ReLU.

wire ofifo_valid;
wire [col*psum_bw-1:0] sfp_out, pmem_out;
wire array_busy, l0_ready, l0_full, core_error;
reg [psum_bw*col-1:0] answer;
reg [psum_bw*col-1:0] actual_raw [0:len_onij-1];
reg [psum_bw*col-1:0] actual_relu [0:len_onij-1];
reg signed [psum_bw-1:0] got, wanted;
reg [8*30:1] w_file_name;
reg [8*256-1:0] header_token;
reg [8*1024-1:0] case_dir, output_dir, file_path, vcd_path;
reg [8*128-1:0] case_name;
integer x_file, x_scan_file, w_file, w_scan_file;
integer acc_file, acc_scan_file, out_file, out_scan_file;
integer kernel_file, relu_file, actual_file, scan_status;
integer t, i, j, k, kij, h, lane;
integer checked_lanes = 0;
integer cycles = 0;

assign inst_q[33] = acc_q;
assign inst_q[32] = CEN_pmem_q;
assign inst_q[31] = WEN_pmem_q;
assign inst_q[30:20] = A_pmem_q;
assign inst_q[19]   = CEN_xmem_q;
assign inst_q[18]   = WEN_xmem_q;
assign inst_q[17:7] = A_xmem_q;
assign inst_q[6]   = ofifo_rd_q;
assign inst_q[5]   = ififo_wr_q;
assign inst_q[4]   = ififo_rd_q;
assign inst_q[3]   = l0_rd_q;
assign inst_q[2]   = l0_wr_q;
assign inst_q[1]   = execute_q; 
assign inst_q[0]   = load_q; 


// Added ports adapt to the existing core; no internal DUT memory is accessed.
core #(.bw(bw), .psum_bw(psum_bw), .col(col), .row(row)) core_instance (
  .clk(clk), .reset(reset), .inst(inst_q), .D_xmem(D_xmem_q),
  .ofifo_valid(ofifo_valid), .sfp_out(sfp_out), .pmem_out(pmem_out),
  .acc_clear(acc_clear_q), .sfu_relu(sfu_relu_q),
  .pmem_write_sel(pmem_write_sel_q), .array_busy(array_busy),
  .l0_ready(l0_ready), .l0_full(l0_full), .error(core_error)
);

// As in the template, one initial block schedules all seven stages.
initial begin
  if (bw != 4 || psum_bw != 32 || row != 8 || col != 8 ||
      len_kij != 9 || len_nij != 36 || len_onij != 16) begin
    $display("FAIL: fixtures require W4A4 8x8, 4x4 input, 3x3 kernel and 32-bit psums");
    $finish_and_return(1);
  end
  if (!$value$plusargs("CASE_DIR=%s", case_dir)) case_dir = ".";
  if (!$value$plusargs("OUTPUT_DIR=%s", output_dir)) output_dir = ".";
  if (!$value$plusargs("CASE_NAME=%s", case_name)) case_name = "single_case";
  if ($value$plusargs("VCD=%s", vcd_path)) begin
    $dumpfile(vcd_path);
    $dumpvars(0, core_tb);
  end

  /////// Setup: reset ///////
  repeat (10) begin
    #0.5 clk = 1'b0; reset = 1;
    #0.5 clk = 1'b1; #0.01;
  end
  #0.5 clk = 1'b0; reset = 0;
  #0.5 clk = 1'b1; #0.01;
  #0.5 clk = 1'b0;
  #0.5 clk = 1'b1; #0.01;

  /////// Stage 1a: write activations to XMEM[0:35] ///////
  $sformat(file_path, "%0s/activation_tile0.txt", case_dir);
  x_file = $fopen(file_path, "r");
  if (x_file == 0) begin
    $display("FAIL: cannot open %0s", file_path);
    $finish_and_return(1);
  end
  for (h = 0; h < 3; h = h + 1) begin
    scan_status = $fscanf(x_file, "%s", header_token);
    if (scan_status != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
  end
  for (t = 0; t < len_nij; t = t + 1) begin
    #0.5 clk = 1'b0;
    x_scan_file = $fscanf(x_file, "%32b", D_xmem);
    if (x_scan_file != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
    A_xmem = t; CEN_xmem = 0; WEN_xmem = 0;
    #0.5 clk = 1'b1; #0.01;
  end
  #0.5 clk = 1'b0; CEN_xmem = 1; WEN_xmem = 1;
  #0.5 clk = 1'b1; #0.01;
  #0.5 clk = 1'b0;
  #0.5 clk = 1'b1; #0.01;
  $fclose(x_file);
  $sformat(file_path, "%0s/kernel_psum.txt", case_dir);
  kernel_file = $fopen(file_path, "r");
  if (kernel_file == 0) begin
    $display("FAIL: cannot open %0s", file_path);
    $finish_and_return(1);
  end
  for (h = 0; h < 3; h = h + 1) begin
    scan_status = $fscanf(kernel_file, "%s", header_token);
    if (scan_status != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
  end

  /////// Repeat stages 1b-5 for all nine kernel positions ///////
  for (kij = 0; kij < len_kij; kij = kij + 1) begin
    case (kij)
      0: w_file_name = "weight_itile0_otile0_kij0.txt";
      1: w_file_name = "weight_itile0_otile0_kij1.txt";
      2: w_file_name = "weight_itile0_otile0_kij2.txt";
      3: w_file_name = "weight_itile0_otile0_kij3.txt";
      4: w_file_name = "weight_itile0_otile0_kij4.txt";
      5: w_file_name = "weight_itile0_otile0_kij5.txt";
      6: w_file_name = "weight_itile0_otile0_kij6.txt";
      7: w_file_name = "weight_itile0_otile0_kij7.txt";
      8: w_file_name = "weight_itile0_otile0_kij8.txt";
    endcase
    $sformat(file_path, "%0s/%0s", case_dir, w_file_name);
    w_file = $fopen(file_path, "r");
    if (w_file == 0) begin
      $display("FAIL: cannot open %0s", file_path);
      $finish_and_return(1);
    end
    for (h = 0; h < 3; h = h + 1) begin
      scan_status = $fscanf(w_file, "%s", header_token);
      if (scan_status != 1) begin
        $display("FAIL: malformed input file %0s", file_path);
        $finish_and_return(1);
      end
    end

    // Reset PEs/FIFOs while preserving XMEM and prior PMEM contents.
    repeat (10) begin
      #0.5 clk = 1'b0; reset = 1;
      #0.5 clk = 1'b1; #0.01;
    end
    #0.5 clk = 1'b0; reset = 0;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1; #0.01;

    /////// Stage 1b: write weights to XMEM[1024:1031] ///////
    for (t = 0; t < col; t = t + 1) begin
      #0.5 clk = 1'b0;
      w_scan_file = $fscanf(w_file, "%32b", D_xmem);
      if (w_scan_file != 1) begin
        $display("FAIL: malformed input file %0s", file_path);
        $finish_and_return(1);
      end
      A_xmem = 1024+t; CEN_xmem = 0; WEN_xmem = 0;
      #0.5 clk = 1'b1; #0.01;
    end
    #0.5 clk = 1'b0; CEN_xmem = 1; WEN_xmem = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1; #0.01;
    $fclose(w_file);
    $display("STAGE 1: case=%0s kernel=%0d SRAM loading complete", case_name, kij);

    /////// Stage 2a: transfer weights from XMEM to L0 ///////
    // Three edges: register read request, read SRAM/register push, then push L0.
    for (t = 0; t < col; t = t + 1) begin
      #0.5 clk = 1'b0; A_xmem = 1024+t; CEN_xmem = 0; WEN_xmem = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; CEN_xmem = 1; l0_wr = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; l0_wr = 0;
      #0.5 clk = 1'b1; #0.01;
    end

    /////// Stage 2b: load PE weights from L0 ///////
    for (t = 0; t < col; t = t + 1) begin
      #0.5 clk = 1'b0; load = 1; l0_rd = 1;
      #0.5 clk = 1'b1; #0.01;
    end
    #0.5 clk = 1'b0; load = 0; l0_rd = 0;
    #0.5 clk = 1'b1; #0.01;
    // Allow weight propagation; 20 cycles cover the fixed 8x8 drain latency.
    repeat (20) begin
      #0.5 clk = 1'b0;
      #0.5 clk = 1'b1; #0.01;
    end
    if (array_busy !== 1'b0) begin
      $display("FAIL: weight pipeline not drained"); $finish_and_return(1);
    end
    $display("STAGE 2: case=%0s kernel=%0d weights loaded", case_name, kij);

    /////// Stage 3: transfer activations from XMEM to L0 ///////
    for (t = 0; t < len_nij; t = t + 1) begin
      #0.5 clk = 1'b0; A_xmem = t; CEN_xmem = 0; WEN_xmem = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; CEN_xmem = 1; l0_wr = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; l0_wr = 0;
      #0.5 clk = 1'b1; #0.01;
    end
    $display("STAGE 3: case=%0s kernel=%0d activation buffered", case_name, kij);

    /////// Stage 4: execute and drain the array ///////
    for (t = 0; t < len_nij; t = t + 1) begin
      #0.5 clk = 1'b0; execute = 1; l0_rd = 1;
      #0.5 clk = 1'b1; #0.01;
    end
    #0.5 clk = 1'b0; execute = 0; l0_rd = 0;
    #0.5 clk = 1'b1; #0.01;
    repeat (20) begin
      #0.5 clk = 1'b0;
      #0.5 clk = 1'b1; #0.01;
    end
    if (array_busy !== 1'b0) begin
      $display("FAIL: execute pipeline not drained"); $finish_and_return(1);
    end
    $display("STAGE 4: case=%0s kernel=%0d execution complete", case_name, kij);

    /////// Stage 5: write OFIFO results to PMEM and verify readback ///////
    for (t = 0; t < len_nij; t = t + 1) begin
      if (ofifo_valid !== 1'b1) begin
        $display("FAIL: OFIFO empty kernel=%0d position=%0d", kij, t);
        $finish_and_return(1);
      end
      #0.5 clk = 1'b0; pmem_write_sel = 0; A_pmem = kij*len_nij+t; CEN_pmem = 0; WEN_pmem = 0; ofifo_rd = 1;
      #0.5 clk = 1'b1; #0.01;
    end
    #0.5 clk = 1'b0; CEN_pmem = 1; WEN_pmem = 1; ofifo_rd = 0;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1; #0.01;
    for (t = 0; t < len_nij; t = t + 1) begin
      #0.5 clk = 1'b0; A_pmem = kij*len_nij+t; CEN_pmem = 0; WEN_pmem = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; CEN_pmem = 1;
      #0.5 clk = 1'b1; #0.01;
      scan_status = $fscanf(kernel_file, "%256b", answer);
      if (scan_status != 1) begin
        $display("FAIL: malformed input file %0s", file_path);
        $finish_and_return(1);
      end
      for (lane = 0; lane < col; lane = lane + 1) begin
        got = $signed(pmem_out[lane*psum_bw +: psum_bw]);
        wanted = $signed(answer[lane*psum_bw +: psum_bw]);
        if (got !== wanted) begin
          $display("FAIL: case=%0s stage=kernel_writeback index=%0d lane=%0d actual=%0d expected=%0d", case_name, kij*len_nij+t, lane, got, wanted);
          $finish_and_return(1);
        end
        checked_lanes = checked_lanes + 1;
      end
    end
    $display("STAGE 5: case=%0s kernel=%0d partials verified", case_name, kij);
  end
  $fclose(kernel_file);

  /////// Stage 6: accumulate nine taps, write back, and verify ///////
  $sformat(file_path, "%0s/out.txt", case_dir);
  out_file = $fopen(file_path, "r");
  if (out_file == 0) begin
    $display("FAIL: cannot open %0s", file_path);
    $finish_and_return(1);
  end
  for (h = 0; h < 3; h = h + 1) begin
    scan_status = $fscanf(out_file, "%s", header_token);
    if (scan_status != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
  end
  $sformat(file_path, "%0s/acc_addr.txt", case_dir);
  acc_file = $fopen(file_path, "r");
  if (acc_file == 0) begin
    $display("FAIL: cannot open %0s", file_path);
    $finish_and_return(1);
  end
  for (h = 0; h < 3; h = h + 1) begin
    scan_status = $fscanf(acc_file, "%s", header_token);
    if (scan_status != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
  end
  for (i = 0; i < len_onij; i = i + 1) begin
    // Preserve per-output reset; scratchpad contents remain intact.
    #0.5 clk = 1'b0; reset = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; reset = 0;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1; #0.01;
    for (j = 0; j < len_kij; j = j + 1) begin
      #0.5 clk = 1'b0;
      acc_scan_file = $fscanf(acc_file, "%11b", A_pmem);
      if (acc_scan_file != 1) begin
        $display("FAIL: malformed input file %0s", file_path);
        $finish_and_return(1);
      end
      CEN_pmem = 0; WEN_pmem = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; CEN_pmem = 1; acc = 1;
      #0.5 clk = 1'b1; #0.01;
      #0.5 clk = 1'b0; acc = 0;
      #0.5 clk = 1'b1; #0.01;
    end
    out_scan_file = $fscanf(out_file, "%256b", answer);
    if (out_scan_file != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
    for (lane = 0; lane < col; lane = lane + 1) begin
      got = $signed(sfp_out[lane*psum_bw +: psum_bw]);
      wanted = $signed(answer[lane*psum_bw +: psum_bw]);
      if (got !== wanted) begin
        $display("FAIL: case=%0s stage=accumulate index=%0d lane=%0d actual=%0d expected=%0d", case_name, i, lane, got, wanted);
        $finish_and_return(1);
      end
      checked_lanes = checked_lanes + 1;
    end
    #0.5 clk = 1'b0; pmem_write_sel = 1; A_pmem = RESULT_BASE+i; CEN_pmem = 0; WEN_pmem = 0;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; CEN_pmem = 1; WEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; A_pmem = RESULT_BASE+i; CEN_pmem = 0; WEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; CEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    for (lane = 0; lane < col; lane = lane + 1) begin
      got = $signed(pmem_out[lane*psum_bw +: psum_bw]);
      wanted = $signed(answer[lane*psum_bw +: psum_bw]);
      if (got !== wanted) begin
        $display("FAIL: case=%0s stage=accumulator_writeback index=%0d lane=%0d actual=%0d expected=%0d", case_name, i, lane, got, wanted);
        $finish_and_return(1);
      end
      checked_lanes = checked_lanes + 1;
    end
    actual_raw[i] = pmem_out;
  end
  $fclose(out_file); $fclose(acc_file);
  $display("STAGE 6: case=%0s accumulation verified", case_name);

  /////// Stage 7: apply ReLU, write back, and verify ///////
  $sformat(file_path, "%0s/relu.txt", case_dir);
  relu_file = $fopen(file_path, "r");
  if (relu_file == 0) begin
    $display("FAIL: cannot open %0s", file_path);
    $finish_and_return(1);
  end
  for (h = 0; h < 3; h = h + 1) begin
    scan_status = $fscanf(relu_file, "%s", header_token);
    if (scan_status != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
  end
  for (i = 0; i < len_onij; i = i + 1) begin
    #0.5 clk = 1'b0; pmem_write_sel = 2; A_pmem = RESULT_BASE+i; CEN_pmem = 0; WEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; CEN_pmem = 1; sfu_relu = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; sfu_relu = 0;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; CEN_pmem = 0; WEN_pmem = 0;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; CEN_pmem = 1; WEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; A_pmem = RESULT_BASE+i; CEN_pmem = 0; WEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    #0.5 clk = 1'b0; CEN_pmem = 1;
    #0.5 clk = 1'b1; #0.01;
    scan_status = $fscanf(relu_file, "%256b", answer);
    if (scan_status != 1) begin
      $display("FAIL: malformed input file %0s", file_path);
      $finish_and_return(1);
    end
    for (lane = 0; lane < col; lane = lane + 1) begin
      got = $signed(pmem_out[lane*psum_bw +: psum_bw]);
      wanted = $signed(answer[lane*psum_bw +: psum_bw]);
      if (got !== wanted) begin
        $display("FAIL: case=%0s stage=relu_writeback index=%0d lane=%0d actual=%0d expected=%0d", case_name, i, lane, got, wanted);
        $finish_and_return(1);
      end
      checked_lanes = checked_lanes + 1;
    end
    actual_relu[i] = pmem_out;
  end
  $fclose(relu_file);
  $display("STAGE 7: case=%0s ReLU verified", case_name);

  /////// Export actual public SRAM readbacks in NCHW decimal order ///////
  $sformat(file_path, "%0s/%0s_actual_raw.txt", output_dir, case_name);
  actual_file = $fopen(file_path, "w");
  if (actual_file == 0) begin
    $display("FAIL: cannot write %0s", file_path); $finish_and_return(1);
  end
  for (k = 0; k < col; k = k + 1)
    for (i = 0; i < len_onij; i = i + 1) begin
      got = $signed(actual_raw[i][k*psum_bw +: psum_bw]);
      $fwrite(actual_file, "%0d\n", got);
    end
  $fclose(actual_file);
  $sformat(file_path, "%0s/%0s_actual_psum.txt", output_dir, case_name);
  actual_file = $fopen(file_path, "w");
  if (actual_file == 0) begin
    $display("FAIL: cannot write %0s", file_path); $finish_and_return(1);
  end
  for (k = 0; k < col; k = k + 1)
    for (i = 0; i < len_onij; i = i + 1) begin
      got = $signed(actual_relu[i][k*psum_bw +: psum_bw]);
      $fwrite(actual_file, "%0d\n", got);
    end
  $fclose(actual_file);
  if (checked_lanes != 2976 || core_error !== 1'b0) begin
    $display("FAIL: incomplete checks or core error"); $finish_and_return(1);
  end
  $display("PASS: template case=%0s checked_lanes=%0d mismatches=0 cycles=%0d", case_name, checked_lanes, cycles);
  $finish_and_return(0);
end

// Preserve the external register stage and register the added SFU controls.
always @ (posedge clk) begin
   inst_w_q   <= inst_w; 
   D_xmem_q   <= D_xmem;
   CEN_xmem_q <= CEN_xmem;
   WEN_xmem_q <= WEN_xmem;
   A_pmem_q   <= A_pmem;
   CEN_pmem_q <= CEN_pmem;
   WEN_pmem_q <= WEN_pmem;
   A_xmem_q   <= A_xmem;
   ofifo_rd_q <= ofifo_rd;
   acc_q      <= acc;
   ififo_wr_q <= ififo_wr;
   ififo_rd_q <= ififo_rd;
   l0_rd_q    <= l0_rd;
   l0_wr_q    <= l0_wr ;
   execute_q  <= execute;
   load_q     <= load;
   acc_clear_q <= acc_clear;
   sfu_relu_q <= sfu_relu;
   pmem_write_sel_q <= pmem_write_sel;
end

// Observe control errors after NBA updates; this monitor does not schedule work.
always @(posedge clk) begin
  cycles = cycles + 1;
  #0.02;
  if (!reset && core_error !== 1'b0) begin
    $display("FAIL: core control error at cycle=%0d inst=%h", cycles, inst_q);
    $finish_and_return(1);
  end
end

initial begin
  #100000;
  $display("FAIL: template testbench timeout");
  $finish_and_return(1);
end
endmodule
`default_nettype wire
