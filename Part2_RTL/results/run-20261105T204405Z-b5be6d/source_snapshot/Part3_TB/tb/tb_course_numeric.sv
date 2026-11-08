`timescale 1ns/1ps
// Synthetic numeric coverage, separate from model-derived layer verification.
module tb_course_numeric;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst = 1;
    reg clear = 0, step = 0, weight_shift = 0;
    reg signed [3:0] weight_in = 0, act_in = 0;
    reg act_valid = 0, psum_valid = 0;
    reg signed [31:0] psum_in = 0;
    wire signed [3:0] weight_s, weight_u, act_s, act_u;
    wire act_valid_s, act_valid_u, valid_s, valid_u;
    wire signed [31:0] result_s, result_u;
    course_ws_pe #(.ACT_UNSIGNED(0)) pe_signed (
        .clk(clk), .rst(rst), .clear(clear), .step(step), .weight_shift(weight_shift),
        .weight_in(weight_in), .weight_out(weight_s), .act_in(act_in), .act_valid_in(act_valid),
        .act_out(act_s), .act_valid_out(act_valid_s), .psum_in(psum_in), .psum_valid_in(psum_valid),
        .psum_out(result_s), .psum_valid_out(valid_s)
    );
    course_ws_pe #(.ACT_UNSIGNED(1)) pe_unsigned (
        .clk(clk), .rst(rst), .clear(clear), .step(step), .weight_shift(weight_shift),
        .weight_in(weight_in), .weight_out(weight_u), .act_in(act_in), .act_valid_in(act_valid),
        .act_out(act_u), .act_valid_out(act_valid_u), .psum_in(psum_in), .psum_valid_in(psum_valid),
        .psum_out(result_u), .psum_valid_out(valid_u)
    );

    reg sfu_relu = 0;
    reg [255:0] sfu_source = 0, sfu_destination = 0;
    wire [255:0] sfu_result;
    course_sfu sfu (.relu(sfu_relu), .source(sfu_source), .destination(sfu_destination), .result(sfu_result));

    reg cmd_valid = 0;
    reg [3:0] cmd = 0;
    reg [10:0] cmd_addr = 0, cmd_aux_addr = 0;
    reg [2:0] cmd_slot = 0;
    reg [255:0] cmd_data = 0;
    wire ready_s, ready_u, busy_s, busy_u, done_s, done_u, error_s, error_u;
    wire [3:0] error_code_s, error_code_u;
    wire rd_valid_s, rd_valid_u;
    wire [255:0] rd_s, rd_u;
    cmd_core #(.ACT_UNSIGNED(0)) core_signed (
        .clk(clk), .rst(rst), .cmd_valid(cmd_valid), .cmd_ready(ready_s), .cmd(cmd),
        .cmd_addr(cmd_addr), .cmd_aux_addr(cmd_aux_addr), .cmd_slot(cmd_slot), .cmd_data(cmd_data),
        .busy(busy_s), .done(done_s), .error(error_s), .error_code(error_code_s),
        .rd_valid(rd_valid_s), .rd_data(rd_s)
    );
    cmd_core #(.ACT_UNSIGNED(1)) core_unsigned (
        .clk(clk), .rst(rst), .cmd_valid(cmd_valid), .cmd_ready(ready_u), .cmd(cmd),
        .cmd_addr(cmd_addr), .cmd_aux_addr(cmd_aux_addr), .cmd_slot(cmd_slot), .cmd_data(cmd_data),
        .busy(busy_u), .done(done_u), .error(error_u), .error_code(error_code_u),
        .rd_valid(rd_valid_u), .rd_data(rd_u)
    );

    integer bases [0:6];
    integer weights [0:7];
    integer src [0:7], dst [0:7];
    integer a_code, w_code, base_index, a_signed, w_signed;
    integer lane, slot, phase, pe_cases = 0, core_vectors = 0, sfu_values = 0;
    integer expected_s, expected_u, expected_lane, inject = 0;
    integer pe_file, core_file, sfu_file;
    string trace_prefix;
    longint signed wide_s, wide_u;
    reg [31:0] weight_word;
    reg [255:0] expected_vector_s, expected_vector_u;

    task automatic issue(input integer operation, input integer address,
                         input integer aux_address, input integer weight_slot,
                         input reg [255:0] data);
        integer accepted;
        begin
            @(negedge clk);
            cmd = operation; cmd_addr = address; cmd_aux_addr = aux_address;
            cmd_slot = weight_slot; cmd_data = data; cmd_valid = 1;
            accepted = 0;
            while (!accepted) begin
                @(posedge clk);
                if (ready_s !== ready_u) $fatal(1, "NUMERIC_MODE_HANDSHAKE_DIFFERENCE");
                if (ready_s === 1) accepted = 1;
            end
            @(negedge clk);
            cmd_valid = 0;
            wait (done_s === 1 && done_u === 1);
            #1;
            if (error_s !== 0 || error_u !== 0 || error_code_s !== 0 || error_code_u !== 0)
                $fatal(1, "NUMERIC_CORE_COMMAND_ERROR op=%0d", operation);
            if ((operation == 10) && (rd_valid_s !== 1 || rd_valid_u !== 1))
                $fatal(1, "NUMERIC_CORE_MISSING_READ");
            if ((operation != 10) && (rd_valid_s !== 0 || rd_valid_u !== 0))
                $fatal(1, "NUMERIC_CORE_UNEXPECTED_READ");
        end
    endtask

    task automatic check_core(input integer activation_code, input integer result_phase);
        integer c, av_s, val_s, val_u;
        begin
            av_s = activation_code < 8 ? activation_code : activation_code - 16;
            for (c=0; c<8; c=c+1) begin
                val_s = 8 * av_s * weights[c];
                val_u = 8 * activation_code * weights[c];
                if (result_phase > 0) begin val_s = 2*val_s; val_u = 2*val_u; end
                if (result_phase == 2) begin
                    if (val_s < 0) val_s = 0;
                    if (val_u < 0) val_u = 0;
                end
                expected_vector_s[32*c +: 32] = val_s;
                expected_vector_u[32*c +: 32] = val_u;
            end
            if (rd_s !== expected_vector_s || rd_u !== expected_vector_u)
                $fatal(1, "NUMERIC_CORE_MISMATCH activation=%0d phase=%0d", activation_code, result_phase);
            $fdisplay(core_file, "%0d %0d %064h %064h", activation_code, result_phase, rd_s, rd_u);
            core_vectors = core_vectors + 1;
        end
    endtask

    initial begin
        #2000000;
        $fatal(1, "NUMERIC_WATCHDOG");
    end

    initial begin
        if (!$value$plusargs("INJECT_MISMATCH=%d", inject)) inject = 0;
        if (!$value$plusargs("TRACE_PREFIX=%s", trace_prefix)) trace_prefix = "";
        pe_file = $fopen({trace_prefix, "pe.trace.txt"}, "w");
        core_file = $fopen({trace_prefix, "core.trace.txt"}, "w");
        sfu_file = $fopen({trace_prefix, "sfu.trace.txt"}, "w");
        if (!pe_file || !core_file || !sfu_file) $fatal(1, "NUMERIC_TRACE_OPEN_FAILED");
        bases[0]=0; bases[1]=1; bases[2]=-1; bases[3]=32'sh7fffffff;
        bases[4]=32'sh80000000; bases[5]=2147483600; bases[6]=-2147483600;
        weights[0]=-8; weights[1]=-1; weights[2]=0; weights[3]=1;
        weights[4]=7; weights[5]=-7; weights[6]=3; weights[7]=-3;
        src[0]=32'sh7fffffff; src[1]=32'sh80000000; src[2]=0; src[3]=-1;
        src[4]=1; src[5]=2147483646; src[6]=-2147483647; src[7]=12345678;
        dst[0]=1; dst[1]=-1; dst[2]=0; dst[3]=1;
        dst[4]=-1; dst[5]=2; dst[6]=-2; dst[7]=-12345678;
        repeat (3) @(negedge clk);
        rst = 0;

        // Each of all 16x16 bit encodings is checked in both modes against
        // seven psum inputs. The psum input is driven afresh, not fed back.
        for (a_code=0; a_code<16; a_code=a_code+1) begin
            for (w_code=0; w_code<16; w_code=w_code+1) begin
                @(negedge clk);
                step=0; weight_shift=1; weight_in=w_code[3:0];
                @(posedge clk); #1;
                if (weight_s !== w_code[3:0] || weight_u !== w_code[3:0])
                    $fatal(1, "NUMERIC_WEIGHT_LOAD_MISMATCH");
                a_signed = a_code < 8 ? a_code : a_code-16;
                w_signed = w_code < 8 ? w_code : w_code-16;
                for (base_index=0; base_index<7; base_index=base_index+1) begin
                    @(negedge clk);
                    weight_shift=0; step=1; act_valid=1; psum_valid=1;
                    act_in=a_code[3:0]; psum_in=bases[base_index];
                    wide_s = bases[base_index]; wide_s = wide_s + a_signed*w_signed;
                    wide_u = bases[base_index]; wide_u = wide_u + a_code*w_signed;
                    expected_s=wide_s[31:0]; expected_u=wide_u[31:0];
                    if (inject && pe_cases == 0) begin
                        expected_u = expected_u ^ 1;
                        $display("NUMERIC_INJECTED_MISMATCH");
                    end
                    @(posedge clk); #1;
                    if (result_s !== expected_s || result_u !== expected_u || valid_s !== 1 || valid_u !== 1)
                        $fatal(1, "NUMERIC_PE_MISMATCH a=%0d w=%0d base=%0d signed=%0d/%0d unsigned=%0d/%0d",
                               a_code, w_code, psum_in, result_s, expected_s, result_u, expected_u);
                    if (act_s !== act_in || act_u !== act_in || act_valid_s !== 1 || act_valid_u !== 1)
                        $fatal(1, "NUMERIC_ACT_TRANSPORT_MISMATCH");
                    $fdisplay(pe_file, "%0d %0d %0d %08h %08h", a_code, w_code, psum_in, result_s, result_u);
                    pe_cases=pe_cases+1;
                end
            end
        end
        @(negedge clk); step=0; psum_in=99; act_in=7;
        @(posedge clk); #1;
        if (result_s !== expected_s || result_u !== expected_u) $fatal(1, "NUMERIC_STALL_CHANGED_PSUM");
        @(negedge clk); step=1; act_valid=0;
        @(posedge clk); #1;
        if (valid_s !== 0 || valid_u !== 0 || result_s !== expected_s || result_u !== expected_u)
            $fatal(1, "NUMERIC_INVALID_CHANGED_PSUM");
        @(negedge clk); clear=1;
        @(posedge clk); #1;
        if (result_s !== 0 || result_u !== 0 || valid_s !== 0 || valid_u !== 0)
            $fatal(1, "NUMERIC_CLEAR_FAILED");
        @(negedge clk); clear=0; step=0;

        // SFU wrapping addition, negative/zero/positive ReLU, including INT_MIN.
        for (lane=0; lane<8; lane=lane+1) begin
            sfu_source[32*lane +: 32]=src[lane];
            sfu_destination[32*lane +: 32]=dst[lane];
        end
        for (phase=0; phase<3; phase=phase+1) begin
            sfu_relu=(phase != 0);
            if (phase == 2) begin
                for (lane=0; lane<8; lane=lane+1) begin
                    wide_s=src[lane]; wide_s=wide_s+dst[lane];
                    sfu_source[32*lane +: 32]=wide_s[31:0];
                end
            end
            #1;
            for (lane=0; lane<8; lane=lane+1) begin
                wide_s=src[lane];
                if (phase != 1) wide_s=wide_s+dst[lane];
                expected_lane=wide_s[31:0];
                if (phase != 0 && expected_lane < 0) expected_lane=0;
                if (sfu_result[32*lane +: 32] !== expected_lane)
                    $fatal(1, "NUMERIC_SFU_MISMATCH phase=%0d lane=%0d", phase, lane);
                $fdisplay(sfu_file, "%0d %0d %08h", phase, lane, sfu_result[32*lane +: 32]);
                sfu_values=sfu_values+1;
            end
        end

        // Public-port integration: L1 -> L0 -> PE -> OFIFO -> psum -> SFU.
        // The identical raw nibbles are interpreted by the two parameter modes.
        for (slot=0; slot<8; slot=slot+1) begin
            for (lane=0; lane<8; lane=lane+1) weight_word[4*lane +: 4]=weights[7-slot];
            issue(1, slot, 0, 0, {224'b0, weight_word});
            issue(3, slot, 0, slot, 0);
        end
        issue(4, 0, 0, 0, 0);
        for (a_code=0; a_code<16; a_code=a_code+1) begin
            for (lane=0; lane<8; lane=lane+1) weight_word[4*lane +: 4]=a_code[3:0];
            issue(1, 128, 0, 0, {224'b0, weight_word});
            issue(5, 128, 0, 0, 0);
            issue(6, 0, 0, 0, 0);
            issue(7, 0, 0, 0, 0);
            issue(10, 0, 0, 0, 0); check_core(a_code, 0);
            issue(5, 128, 0, 0, 0);
            issue(6, 0, 0, 0, 0);
            issue(7, 1, 0, 0, 0);
            issue(11, 2, 0, 0, 0);
            issue(8, 0, 2, 0, 0);
            issue(8, 1, 2, 0, 0);
            issue(10, 2, 0, 0, 0); check_core(a_code, 1);
            issue(9, 2, 0, 0, 0);
            issue(10, 2, 0, 0, 0); check_core(a_code, 2);
        end
        $fclose(pe_file); $fclose(core_file); $fclose(sfu_file);
        $display("COURSE_NUMERIC_PASS pe_cases=%0d modes=2 core_vectors=%0d sfu_values=%0d", pe_cases, core_vectors, sfu_values);
        $finish;
    end
endmodule
