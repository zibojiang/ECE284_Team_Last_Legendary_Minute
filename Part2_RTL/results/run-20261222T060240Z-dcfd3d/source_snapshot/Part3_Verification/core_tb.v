// Created by prof. Mingu Kang @VVIP Lab in UCSD ECE department
// Please do not spread this code without permission
//
// ---------------------------------------------------------------------------
// Team Last Legendary Minute, 2026-11-02: the course template with every "..."
// placeholder filled, plus stage 6 (accumulate in SFU, store back to psum SRAM),
// stage 7 (ReLU in SFU, store back), a read-back of both stored regions, an error
// counter and CORE_TB_PASS / CORE_TB_FAIL marker lines. Plain Verilog-2001.
// Design note: docs/overnight/2026-11-02/PART3_DESIGN.md
//
// Data files are read from `DATA_DIR (default "../datafiles/": run from sim/).
// Each role accepts several names; exactly ONE must exist (two -> CORE_TB_FAIL
// reason=ambiguous_..., so a dropped-in grader file is never silently ignored):
//   activation : input.txt | activation.txt | activation_tile0.txt  (36 lines)
//   weight     : weight.txt (9 x 8 lines, kij-major) | weight_itile0_otile0_kij0..8.txt
//   expected   : psum.txt | out.txt  (16 lines, final ReLU output)
//   always     : acc_address.txt (16 x 9 lines %11b, onij-major, no header)
// Data lines are binary, MSB first; any line starting with '#' and blank lines are
// skipped (the template's "three comment lines" are therefore also accepted).
// An expected file with a negative lane is treated as pre-ReLU and is checked
// right after accumulation instead.
// +check_intermediate also checks psum_kij.txt (324 raw psums, read back from
// psum SRAM) and psum_acc.txt (16 accumulated, pre-ReLU outputs).
// Define CORE_TB_NO_VCD to skip the VCD dump.
// ---------------------------------------------------------------------------
`timescale 1ns/1ps

`ifndef DATA_DIR
`define DATA_DIR "../datafiles/"
`endif

module core_tb;

parameter bw = 4;
parameter psum_bw = 32;  // team 2026-12-21: 32-bit psums (template default 16). For 16-bit psum files
                         // override it, e.g. iverilog -Pcore_tb.psum_bw=16 ...
parameter len_kij = 9;
parameter len_onij = 16;
parameter col = 8;
parameter row = 8;
parameter len_nij = 36;
// ---- team additions: psum SRAM memory map and watchdog ----
parameter ACC_BASE   = 512;  // stage 6: accumulated (pre-ReLU) outputs
parameter RELU_BASE  = 768;  // stage 7: ReLU outputs
parameter WAIT_LIMIT = 200;  // cycles to wait for ofifo_valid

reg clk = 0;
reg reset = 1;

wire [33:0] inst_q;

reg [1:0]  inst_w_q = 0;
reg [bw*row-1:0] D_xmem_q = 0;
reg CEN_xmem = 1;
reg WEN_xmem = 1;
reg [10:0] A_xmem = 0;
reg CEN_xmem_q = 1;
reg WEN_xmem_q = 1;
reg [10:0] A_xmem_q = 0;
reg CEN_pmem = 1;
reg WEN_pmem = 1;
reg [10:0] A_pmem = 0;
reg CEN_pmem_q = 1;
reg WEN_pmem_q = 1;
reg [10:0] A_pmem_q = 0;
reg ofifo_rd_q = 0;
reg ififo_wr_q = 0;
reg ififo_rd_q = 0;
reg l0_rd_q = 0;
reg l0_wr_q = 0;
reg execute_q = 0;
reg load_q = 0;
reg acc_q = 0;
reg acc = 0;
reg relu = 0;    // team: extra instruction bit (inst_relu), SFU ReLU select
reg relu_q = 0;

reg [1:0]  inst_w;
reg [bw*row-1:0] D_xmem;
reg [psum_bw*col-1:0] answer;


reg ofifo_rd;
reg ififo_wr;
reg ififo_rd;
reg l0_rd;
reg l0_wr;
reg execute;
reg load;
reg [8*30:1] stringvar;
reg [8*128:1] w_file_name;  // team: widened from 8*30 for the DATA_DIR prefix
wire ofifo_valid;
wire [col*psum_bw-1:0] sfp_out;

integer x_file, x_scan_file ; // file_handler
integer w_file, w_scan_file ; // file_handler
integer acc_file, acc_scan_file ; // file_handler
integer out_file, out_scan_file ; // file_handler
integer captured_data;
integer t, i, j, k, kij;
integer error;

// ---- team additions ----
integer weight_single, check_inter, final_pre_relu, checks, wait_cycles, o, a;
integer f_try, n_found, rv_ok, line_n, line_b, line_done;
reg [8*32:1] act_name, wgt_name, exp_name;
reg [8*1024-1:0] line_buf;  // byte k = bits [8k+7:8k]
reg [7:0] line_c0;
reg [255:0] rv;
integer f_aux, f_aux_scan, cycles, c_kij_done, c_raw_done, c_acc_done, c_relu_done;
reg [psum_bw*col-1:0] exp_final [0:len_onij-1];
reg [psum_bw*col-1:0] exp_acc   [0:len_onij-1];
reg [psum_bw*col-1:0] exp_kij   [0:len_kij*len_nij-1];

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


core  #(.bw(bw), .psum_bw(psum_bw), .col(col), .row(row)) core_instance (
	.clk(clk),
	.inst(inst_q),
	.inst_relu(relu_q),
	.ofifo_valid(ofifo_valid),
        .D_xmem(D_xmem_q),
        .sfp_out(sfp_out),
	.reset(reset));


// ---- team helpers ----
function [psum_bw*col-1:0] relu_vec;
  input [psum_bw*col-1:0] v;
  integer l;
  begin
    relu_vec = v;
    for (l=0; l<col; l=l+1)
      if (v[psum_bw*l+psum_bw-1]) relu_vec[psum_bw*l +: psum_bw] = {psum_bw{1'b0}};
  end
endfunction

function has_negative;
  input [psum_bw*col-1:0] v;
  integer l;
  begin
    has_negative = 0;
    for (l=0; l<col; l=l+1)
      if (v[psum_bw*l+psum_bw-1] !== 1'b0) has_negative = 1;
  end
endfunction

task check_vec;
  input [8*24:1] what;
  input integer index;
  input [psum_bw*col-1:0] got;
  input [psum_bw*col-1:0] want;
  begin
    checks = checks + 1;
    if (got !== want) begin
      error = error + 1;
      $display("MISMATCH %0s index=%0d", what, index);
      $display("sfpout: %b", got);
      $display("answer: %b", want);
    end
  end
endtask

task file_error;
  input [8*64:1] what;  // 2026-11-03: was 8*40, truncated the 41-char "expected output file has extra data lines"
  begin
    error = error + 1;
    $display("FILE_ERROR %0s", what);
  end
endtask

// Read the next data line of fd into rv (rv_ok=1). Skips '#' lines and blank
// lines; rv_ok=0 at end of file or on a line that is not a binary number.
task read_line_vec;
  input integer fd;
  begin
    rv_ok = 0;
    line_done = 0;
    while (!line_done) begin
      line_buf = 0;
      line_n = $fgets(line_buf, fd);
      if (line_n == 0) line_done = 1;
      else begin
        line_c0 = 0;
        for (line_b = 1023; line_b >= 0; line_b = line_b - 1)
          if (line_c0 == 0 && line_buf[8*line_b +: 8] != 0 && line_buf[8*line_b +: 8] != " " &&
              line_buf[8*line_b +: 8] != 8'h09 && line_buf[8*line_b +: 8] != 8'h0d &&
              line_buf[8*line_b +: 8] != 8'h0a)
            line_c0 = line_buf[8*line_b +: 8];
        if (line_c0 != 0 && line_c0 != "#") begin
          rv = 0;
          if ($sscanf(line_buf, "%b", rv) == 1) rv_ok = 1;
          else $display("FILE_ERROR line is not a binary number");
          line_done = 1;
        end
      end
    end
  end
endtask

// Read psum SRAM word `addr` through the SFU: reset clears sfp, read, acc once.
// Returns at a negedge with sfp_out = pmem[addr] (or its ReLU). Leaves inst idle.
task sfu_read;
  input [10:0] addr;
  input use_relu;
  begin
    #0.5 clk = 1'b0; reset = 1;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; reset = 0; CEN_pmem = 0; WEN_pmem = 1; A_pmem = addr;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; CEN_pmem = 1; acc = 1; relu = use_relu;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; acc = 0; relu = 0;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0;
  end
endtask

initial cycles = 0;
always @(posedge clk) cycles = cycles + 1;

initial begin  // global watchdog
  #1000000;
  $display("CORE_TB_FAIL errors=%0d reason=global_timeout", error + 1);
  $finish;
end


initial begin

  inst_w   = 0;
  D_xmem   = 0;
  CEN_xmem = 1;
  WEN_xmem = 1;
  A_xmem   = 0;
  ofifo_rd = 0;
  ififo_wr = 0;
  ififo_rd = 0;
  l0_rd    = 0;
  l0_wr    = 0;
  execute  = 0;
  load     = 0;
  relu     = 0;
  error    = 0;
  checks   = 0;

`ifndef CORE_TB_NO_VCD
  $dumpfile("core_tb.vcd");
  $dumpvars(0,core_tb);
`endif

  // ---- team: resolve data file names (one per role) and load expected outputs ----
  check_inter = $test$plusargs("check_intermediate");
  x_file = 0; n_found = 0;
  f_try = $fopen({`DATA_DIR, "input.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; x_file = f_try; act_name = "input.txt"; end
  f_try = $fopen({`DATA_DIR, "activation.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; x_file = f_try; act_name = "activation.txt"; end
  f_try = $fopen({`DATA_DIR, "activation_tile0.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; x_file = f_try; act_name = "activation_tile0.txt"; end
  if (n_found != 1) begin
    $display("CORE_TB_FAIL errors=1 reason=%0s_activation_file (need exactly one of input.txt, activation.txt, activation_tile0.txt in %0s)",
             n_found == 0 ? "missing" : "ambiguous", `DATA_DIR);
    $finish;
  end
  n_found = 0;
  f_try = $fopen({`DATA_DIR, "weight.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; $fclose(f_try); weight_single = 1; wgt_name = "weight.txt"; end
  f_try = $fopen({`DATA_DIR, "weight_itile0_otile0_kij0.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; $fclose(f_try); weight_single = 0; wgt_name = "weight_itile0_otile0_kij*.txt"; end
  if (n_found != 1) begin
    $display("CORE_TB_FAIL errors=1 reason=%0s_weight_file (need exactly one of weight.txt, weight_itile0_otile0_kij0..8.txt in %0s)",
             n_found == 0 ? "missing" : "ambiguous", `DATA_DIR);
    $finish;
  end
  out_file = 0; n_found = 0;
  f_try = $fopen({`DATA_DIR, "psum.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; out_file = f_try; exp_name = "psum.txt"; end
  f_try = $fopen({`DATA_DIR, "out.txt"}, "r");
  if (f_try != 0) begin n_found = n_found + 1; out_file = f_try; exp_name = "out.txt"; end
  if (n_found != 1) begin
    $display("CORE_TB_FAIL errors=1 reason=%0s_expected_file (need exactly one of psum.txt, out.txt in %0s)",
             n_found == 0 ? "missing" : "ambiguous", `DATA_DIR);
    $finish;
  end
  acc_file = $fopen({`DATA_DIR, "acc_address.txt"}, "r");
  if (acc_file == 0) begin
    $display("CORE_TB_FAIL errors=1 reason=missing_acc_address_file data_dir=%0s", `DATA_DIR);
    $finish;
  end
  $display("CORE_TB_INFO files: activation=%0s weight=%0s expected=%0s data_dir=%0s check_intermediate=%0d",
           act_name, wgt_name, exp_name, `DATA_DIR, check_inter);

  // (template: the first three comment lines are skipped; read_line_vec skips every '#' line)
  for (o=0; o<len_onij; o=o+1) begin
    read_line_vec(out_file);
    if (!rv_ok) file_error("expected output file too short/bad");
    exp_final[o] = rv[psum_bw*col-1:0];
  end
  read_line_vec(out_file);
  if (rv_ok) file_error("expected output file has extra data lines");
  $fclose(out_file);
  final_pre_relu = 0;
  for (o=0; o<len_onij; o=o+1)
    if (has_negative(exp_final[o])) final_pre_relu = 1;
  $display("CORE_TB_INFO expected_final=%0s", final_pre_relu ? "pre_relu" : "relu");

  if (check_inter) begin
    f_aux = $fopen({`DATA_DIR, "psum_kij.txt"}, "r");
    if (f_aux == 0) file_error("missing psum_kij.txt");
    else begin
      for (a=0; a<len_kij*len_nij; a=a+1) begin
        read_line_vec(f_aux);
        if (!rv_ok) file_error("psum_kij.txt too short/bad");
        exp_kij[a] = rv[psum_bw*col-1:0];
      end
      $fclose(f_aux);
    end
    f_aux = $fopen({`DATA_DIR, "psum_acc.txt"}, "r");
    if (f_aux == 0) file_error("missing psum_acc.txt");
    else begin
      for (o=0; o<len_onij; o=o+1) begin
        read_line_vec(f_aux);
        if (!rv_ok) file_error("psum_acc.txt too short/bad");
        exp_acc[o] = rv[psum_bw*col-1:0];
      end
      $fclose(f_aux);
    end
  end

  //////// Reset /////////
  #0.5 clk = 1'b0;   reset = 1;
  #0.5 clk = 1'b1;

  for (i=0; i<10 ; i=i+1) begin
    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1;
  end

  #0.5 clk = 1'b0;   reset = 0;
  #0.5 clk = 1'b1;

  #0.5 clk = 1'b0;
  #0.5 clk = 1'b1;
  /////////////////////////

  /////// Activation data writing to memory ///////
  for (t=0; t<len_nij; t=t+1) begin
    #0.5 clk = 1'b0;  read_line_vec(x_file); D_xmem = rv[bw*row-1:0]; WEN_xmem = 0; CEN_xmem = 0; if (t>0) A_xmem = A_xmem + 1;
                      if (!rv_ok) file_error("activation file too short/bad");
    #0.5 clk = 1'b1;
  end

  #0.5 clk = 1'b0;  WEN_xmem = 1;  CEN_xmem = 1; A_xmem = 0;
  #0.5 clk = 1'b1;

  $fclose(x_file);
  /////////////////////////////////////////////////

  // team: weight.txt keeps all kij in one file (kij-major, 8 lines per kij)
  if (weight_single) w_file = $fopen({`DATA_DIR, "weight.txt"}, "r");


  for (kij=0; kij<9; kij=kij+1) begin  // kij loop

    if (!weight_single) begin
    case(kij)
     0: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij0.txt"};
     1: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij1.txt"};
     2: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij2.txt"};
     3: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij3.txt"};
     4: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij4.txt"};
     5: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij5.txt"};
     6: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij6.txt"};
     7: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij7.txt"};
     8: w_file_name = {`DATA_DIR, "weight_itile0_otile0_kij8.txt"};
    endcase


    w_file = $fopen(w_file_name, "r");
    if (w_file == 0) begin
      $display("CORE_TB_FAIL errors=%0d reason=missing_weight_file kij=%0d", error + 1, kij);
      $finish;
    end
    // (template skipped the first three comment lines here; read_line_vec skips every '#' line)
    end

    #0.5 clk = 1'b0;   reset = 1;
    #0.5 clk = 1'b1;

    for (i=0; i<10 ; i=i+1) begin
      #0.5 clk = 1'b0;
      #0.5 clk = 1'b1;
    end

    #0.5 clk = 1'b0;   reset = 0;
    #0.5 clk = 1'b1;

    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1;





    /////// Kernel data writing to memory ///////

    A_xmem = 11'b10000000000;

    for (t=0; t<col; t=t+1) begin
      #0.5 clk = 1'b0;  read_line_vec(w_file); D_xmem = rv[bw*row-1:0]; WEN_xmem = 0; CEN_xmem = 0; if (t>0) A_xmem = A_xmem + 1;
                        if (!rv_ok) file_error("weight file too short/bad");
      #0.5 clk = 1'b1;
    end

    #0.5 clk = 1'b0;  WEN_xmem = 1;  CEN_xmem = 1; A_xmem = 0;
    #0.5 clk = 1'b1;
    /////////////////////////////////////



    /////// Kernel data writing to L0 ///////
    // Stage 2a: read xmem[1024+t] and write it to L0 weight slot in ONE instruction
    // (corelet delays l0_wr by the HW7 read latency; A_xmem[10]=1 selects weights).
    A_xmem = 11'b10000000000;

    for (t=0; t<col; t=t+1) begin
      #0.5 clk = 1'b0;  WEN_xmem = 1; CEN_xmem = 0; l0_wr = 1; if (t>0) A_xmem = A_xmem + 1;
      #0.5 clk = 1'b1;
    end

    #0.5 clk = 1'b0;  WEN_xmem = 1;  CEN_xmem = 1; A_xmem = 0; l0_wr = 0;
    #0.5 clk = 1'b1;
    /////////////////////////////////////



    /////// Kernel loading to PEs ///////
    // Stage 2b: eight west-to-east shifts from L0 into the PE weight registers.
    for (t=0; t<col; t=t+1) begin
      #0.5 clk = 1'b0;  l0_rd = 1; load = 1;
      #0.5 clk = 1'b1;
    end
    /////////////////////////////////////



    ////// provide some intermission to clear up the kernel loading ///
    #0.5 clk = 1'b0;  load = 0; l0_rd = 0;
    #0.5 clk = 1'b1;


    for (i=0; i<10 ; i=i+1) begin
      #0.5 clk = 1'b0;
      #0.5 clk = 1'b1;
    end
    /////////////////////////////////////



    /////// Activation data writing to L0 ///////
    // Interleaved with Execution below: L0 holds one activation vector and the
    // weight-stationary array processes one vector per pass (not pipelined).
    /////////////////////////////////////



    /////// Execution ///////
    for (t=0; t<len_nij; t=t+1) begin
      // Stage 3: activation xmem[t] -> L0 (A_xmem[10]=0 selects the activation register)
      #0.5 clk = 1'b0;  WEN_xmem = 1; CEN_xmem = 0; A_xmem = t; l0_wr = 1;
      #0.5 clk = 1'b1;
      // Stage 4: execute one 8x8 pass on that activation vector
      #0.5 clk = 1'b0;  CEN_xmem = 1; A_xmem = 0; l0_wr = 0; l0_rd = 1; execute = 1;
      #0.5 clk = 1'b1;
      #0.5 clk = 1'b0;  l0_rd = 0; execute = 0;
      #0.5 clk = 1'b1;
      // Stage 5: wait (at a negedge) for ofifo_valid, then OFIFO -> psum SRAM
      #0.5 clk = 1'b0;
      wait_cycles = 0;
      while (ofifo_valid !== 1'b1 && wait_cycles < WAIT_LIMIT) begin
        #0.5 clk = 1'b1;
        #0.5 clk = 1'b0;
        wait_cycles = wait_cycles + 1;
      end
      if (ofifo_valid !== 1'b1) begin
        error = error + 1;
        $display("WATCHDOG ofifo_valid kij=%0d nij=%0d", kij, t);
      end
      ofifo_rd = 1; CEN_pmem = 0; WEN_pmem = 0; A_pmem = kij*len_nij + t;
      #0.5 clk = 1'b1;
      #0.5 clk = 1'b0;  ofifo_rd = 0; CEN_pmem = 1; WEN_pmem = 1; A_pmem = 0;
      #0.5 clk = 1'b1;
    end
    /////////////////////////////////////



    //////// OFIFO READ ////////
    // Ideally, OFIFO should be read while execution, but we have enough ofifo
    // depth so we can fetch out after execution.
    // Team: our OFIFO holds two vectors, so each vector is read right after its
    // execution (stage 5, inside the loop above) to psum SRAM address kij*len_nij+nij.
    /////////////////////////////////////

    if (!weight_single) $fclose(w_file);

  end  // end of kij loop

  if (weight_single) $fclose(w_file);
  c_kij_done = cycles;


  ////////// team: raw psum check (stage 5 result, read back from psum SRAM) /////////
  if (check_inter) begin
    $display("############ Verification of raw psums in psum SRAM #############");
    for (a=0; a<len_kij*len_nij; a=a+1) begin
      sfu_read(a, 1'b0);
      check_vec("raw_psum", a, sfp_out, exp_kij[a]);
    end
  end
  c_raw_done = cycles;


  ////////// Accumulation /////////
  // Stage 6: the template accumulation loop (acc_address.txt), then store back the
  // accumulated vector to psum SRAM ACC_BASE+onij with data = sfp_out.
  // (Expected outputs were loaded at the start; see exp_final.)

  $display("############ Verification Start during accumulation #############");

  for (i=0; i<len_onij+1; i=i+1) begin

    #0.5 clk = 1'b0;  CEN_pmem = 1; WEN_pmem = 1;
    #0.5 clk = 1'b1;

    if (i>0) begin
       // pre-ReLU accumulation result of output i-1 (ReLU applied only for the comparison
       // when the expected file holds ReLU outputs; the stored value stays pre-ReLU)
       answer = exp_final[i-1];
       checks = checks + 1;
       if ((final_pre_relu ? sfp_out : relu_vec(sfp_out)) === answer)
         $display("%2d-th output featuremap Data matched! :D (stage 6 accumulation%0s)", i,
                  final_pre_relu ? "" : "; ReLU applied by the TB for this comparison, hardware ReLU checked in stage 7");
       else begin
         $display("%2d-th output featuremap Data ERROR!!", i);
         $display("sfpout: %b", final_pre_relu ? sfp_out : relu_vec(sfp_out));
         $display("answer: %b", answer);
         error = error + 1;
       end
       if (check_inter) check_vec("accumulated", i-1, sfp_out, exp_acc[i-1]);
    end

    if (i<len_onij) begin

    #0.5 clk = 1'b0; reset = 1;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; reset = 0;
    #0.5 clk = 1'b1;

    for (j=0; j<len_kij+1; j=j+1) begin

      #0.5 clk = 1'b0;
        if (j<len_kij) begin CEN_pmem = 0; WEN_pmem = 1; acc_scan_file = $fscanf(acc_file,"%11b", A_pmem);
                             if (acc_scan_file != 1) file_error("acc_address.txt too short"); end
                       else  begin CEN_pmem = 1; WEN_pmem = 1; end

        if (j>0)  acc = 1;
      #0.5 clk = 1'b1;
    end

    // store back: write sfp_out (pre-ReLU accumulated vector) to ACC_BASE+i
    #0.5 clk = 1'b0; acc = 0; CEN_pmem = 0; WEN_pmem = 0; A_pmem = ACC_BASE + i;
    #0.5 clk = 1'b1;

    end
  end

  $fclose(acc_file);
  c_acc_done = cycles;
  //////////////////////////////////


  ////////// team: Stage 7 - ReLU in SFU and store back /////////
  $display("############ Stage 7: ReLU in SFU and store back #############");
  for (o=0; o<len_onij; o=o+1) begin
    #0.5 clk = 1'b0; reset = 1;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; reset = 0; CEN_pmem = 0; WEN_pmem = 1; A_pmem = ACC_BASE + o;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; CEN_pmem = 1; acc = 1; relu = 1;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; acc = 0; relu = 0; CEN_pmem = 0; WEN_pmem = 0; A_pmem = RELU_BASE + o;
    #0.5 clk = 1'b1;
    #0.5 clk = 1'b0; CEN_pmem = 1; WEN_pmem = 1; A_pmem = 0;
    #0.5 clk = 1'b1;
    check_vec("relu", o, sfp_out, final_pre_relu ? relu_vec(exp_final[o]) : exp_final[o]);
  end
  c_relu_done = cycles;


  ////////// team: read back both stored regions of psum SRAM /////////
  $display("############ Read-back of stored accumulation and ReLU outputs #############");
  for (o=0; o<len_onij; o=o+1) begin
    sfu_read(ACC_BASE + o, 1'b0);
    check_vec("stored_accumulated", o, final_pre_relu ? sfp_out : relu_vec(sfp_out), exp_final[o]);
    if (check_inter) check_vec("stored_acc_exact", o, sfp_out, exp_acc[o]);
    sfu_read(RELU_BASE + o, 1'b0);
    check_vec("stored_relu", o, sfp_out, final_pre_relu ? relu_vec(exp_final[o]) : exp_final[o]);
  end


  $display("CORE_TB_CYCLES total=%0d stages1to5=%0d raw_check=%0d stage6=%0d stage7=%0d readback=%0d", cycles,
           c_kij_done, c_raw_done - c_kij_done, c_acc_done - c_raw_done, c_relu_done - c_acc_done, cycles - c_relu_done);
  if (error == 0) begin
  	$display("############ No error detected ##############");
  	$display("########### Project Completed !! ############");
  	$display("CORE_TB_PASS errors=0 checks=%0d activation=%0s weight=%0s expected=%0s expected_final=%0s check_intermediate=%0d",
  	         checks, act_name, wgt_name, exp_name, final_pre_relu ? "pre_relu" : "relu", check_inter);
  end
  else
  	$display("CORE_TB_FAIL errors=%0d checks=%0d", error, checks);

  //////////////////////////////////

  for (t=0; t<10; t=t+1) begin
    #0.5 clk = 1'b0;
    #0.5 clk = 1'b1;
  end

  #10 $finish;

end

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
   relu_q     <= relu;
   ififo_wr_q <= ififo_wr;
   ififo_rd_q <= ififo_rd;
   l0_rd_q    <= l0_rd;
   l0_wr_q    <= l0_wr ;
   execute_q  <= execute;
   load_q     <= load;
end


endmodule
