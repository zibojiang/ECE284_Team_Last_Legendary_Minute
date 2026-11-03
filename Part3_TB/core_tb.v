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
//   2026 names : input.txt, weight.txt (3 header lines + 9 x 8 lines, kij-major), psum.txt
//   2025 names : activation_tile0.txt, weight_itile0_otile0_kij0..8.txt, out.txt
//   both       : acc_address.txt (16 x 9 lines %11b, onij-major, no header)
// input.txt present -> 2026 names, else 2025 names. psum.txt / out.txt hold the
// final ReLU outputs; a file with a negative lane is treated as pre-ReLU and is
// checked right after accumulation instead.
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
parameter psum_bw = 16;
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
integer scheme2026, check_inter, final_pre_relu, checks, wait_cycles, o, a;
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
  input [8*40:1] what;
  begin
    error = error + 1;
    $display("FILE_ERROR %0s", what);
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

  // ---- team: choose the file-naming scheme and load expected outputs ----
  check_inter = $test$plusargs("check_intermediate");
  x_file = $fopen({`DATA_DIR, "input.txt"}, "r");
  scheme2026 = (x_file != 0);
  if (!scheme2026) x_file = $fopen({`DATA_DIR, "activation_tile0.txt"}, "r");
  if (x_file == 0) begin
    $display("CORE_TB_FAIL errors=1 reason=missing_activation_file data_dir=%0s", `DATA_DIR);
    $finish;
  end
  if (scheme2026) out_file = $fopen({`DATA_DIR, "psum.txt"}, "r");
  else            out_file = $fopen({`DATA_DIR, "out.txt"}, "r");
  acc_file = $fopen({`DATA_DIR, "acc_address.txt"}, "r");
  if (out_file == 0 || acc_file == 0) begin
    $display("CORE_TB_FAIL errors=1 reason=missing_expected_or_acc_address_file data_dir=%0s", `DATA_DIR);
    $finish;
  end
  $display("CORE_TB_INFO scheme=%0s data_dir=%0s check_intermediate=%0d", scheme2026 ? "2026" : "2025", `DATA_DIR, check_inter);

  // Following three lines are to remove the first three comment lines of the file
  out_scan_file = $fscanf(out_file,"%s", answer);
  out_scan_file = $fscanf(out_file,"%s", answer);
  out_scan_file = $fscanf(out_file,"%s", answer);
  for (o=0; o<len_onij; o=o+1) begin
    out_scan_file = $fscanf(out_file,"%b", answer);
    if (out_scan_file != 1) file_error("expected output file too short");
    exp_final[o] = answer;
  end
  $fclose(out_file);
  final_pre_relu = 0;
  for (o=0; o<len_onij; o=o+1)
    if (has_negative(exp_final[o])) final_pre_relu = 1;
  $display("CORE_TB_INFO expected_final=%0s", final_pre_relu ? "pre_relu" : "relu");

  if (check_inter) begin
    f_aux = $fopen({`DATA_DIR, "psum_kij.txt"}, "r");
    if (f_aux == 0) file_error("missing psum_kij.txt");
    else begin
      for (k=0; k<3; k=k+1) f_aux_scan = $fscanf(f_aux, "%s", captured_data);
      for (a=0; a<len_kij*len_nij; a=a+1) begin
        f_aux_scan = $fscanf(f_aux, "%b", answer);
        if (f_aux_scan != 1) file_error("psum_kij.txt too short");
        exp_kij[a] = answer;
      end
      $fclose(f_aux);
    end
    f_aux = $fopen({`DATA_DIR, "psum_acc.txt"}, "r");
    if (f_aux == 0) file_error("missing psum_acc.txt");
    else begin
      for (k=0; k<3; k=k+1) f_aux_scan = $fscanf(f_aux, "%s", captured_data);
      for (o=0; o<len_onij; o=o+1) begin
        f_aux_scan = $fscanf(f_aux, "%b", answer);
        if (f_aux_scan != 1) file_error("psum_acc.txt too short");
        exp_acc[o] = answer;
      end
      $fclose(f_aux);
    end
  end

  // Following three lines are to remove the first three comment lines of the file
  x_scan_file = $fscanf(x_file,"%s", captured_data);
  x_scan_file = $fscanf(x_file,"%s", captured_data);
  x_scan_file = $fscanf(x_file,"%s", captured_data);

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
    #0.5 clk = 1'b0;  x_scan_file = $fscanf(x_file,"%32b", D_xmem); WEN_xmem = 0; CEN_xmem = 0; if (t>0) A_xmem = A_xmem + 1;
                      if (x_scan_file != 1) file_error("activation file too short");
    #0.5 clk = 1'b1;
  end

  #0.5 clk = 1'b0;  WEN_xmem = 1;  CEN_xmem = 1; A_xmem = 0;
  #0.5 clk = 1'b1;

  $fclose(x_file);
  /////////////////////////////////////////////////

  // team: the 2026 scheme keeps all kij in one weight.txt (3 header lines once)
  if (scheme2026) begin
    w_file = $fopen({`DATA_DIR, "weight.txt"}, "r");
    if (w_file == 0) begin
      $display("CORE_TB_FAIL errors=%0d reason=missing_weight.txt", error + 1);
      $finish;
    end
    w_scan_file = $fscanf(w_file,"%s", captured_data);
    w_scan_file = $fscanf(w_file,"%s", captured_data);
    w_scan_file = $fscanf(w_file,"%s", captured_data);
  end


  for (kij=0; kij<9; kij=kij+1) begin  // kij loop

    if (!scheme2026) begin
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
    // Following three lines are to remove the first three comment lines of the file
    w_scan_file = $fscanf(w_file,"%s", captured_data);
    w_scan_file = $fscanf(w_file,"%s", captured_data);
    w_scan_file = $fscanf(w_file,"%s", captured_data);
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
      #0.5 clk = 1'b0;  w_scan_file = $fscanf(w_file,"%32b", D_xmem); WEN_xmem = 0; CEN_xmem = 0; if (t>0) A_xmem = A_xmem + 1;
                        if (w_scan_file != 1) file_error("weight file too short");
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

    if (!scheme2026) $fclose(w_file);

  end  // end of kij loop

  if (scheme2026) $fclose(w_file);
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
         $display("%2d-th output featuremap Data matched! :D", i);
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


  ////////// team: Stage 7 — ReLU in SFU and store back /////////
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
  	$display("CORE_TB_PASS errors=0 checks=%0d scheme=%0s expected_final=%0s check_intermediate=%0d",
  	         checks, scheme2026 ? "2026" : "2025", final_pre_relu ? "pre_relu" : "relu", check_inter);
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
