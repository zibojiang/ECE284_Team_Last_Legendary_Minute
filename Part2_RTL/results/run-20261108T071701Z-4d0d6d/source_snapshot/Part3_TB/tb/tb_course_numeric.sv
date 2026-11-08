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
    ws_pe #(.ACT_UNSIGNED(0)) pe_signed (
        .clk(clk), .rst(rst), .clear(clear), .step(step), .weight_shift(weight_shift),
        .weight_in(weight_in), .weight_out(weight_s), .act_in(act_in), .act_valid_in(act_valid),
        .act_out(act_s), .act_valid_out(act_valid_s), .psum_in(psum_in), .psum_valid_in(psum_valid),
        .psum_out(result_s), .psum_valid_out(valid_s)
    );
    ws_pe #(.ACT_UNSIGNED(1)) pe_unsigned (
        .clk(clk), .rst(rst), .clear(clear), .step(step), .weight_shift(weight_shift),
        .weight_in(weight_in), .weight_out(weight_u), .act_in(act_in), .act_valid_in(act_valid),
        .act_out(act_u), .act_valid_out(act_valid_u), .psum_in(psum_in), .psum_valid_in(psum_valid),
        .psum_out(result_u), .psum_valid_out(valid_u)
    );

    reg sfu_relu = 0;
    reg [255:0] sfu_source = 0, sfu_destination = 0;
    wire [255:0] sfu_result;
    sfu sfu (.relu(sfu_relu), .source(sfu_source), .destination(sfu_destination), .result(sfu_result));

    // Current course interface: drive only inst/D_xmem and observe public outputs.
    // All SRAM controls are inactive in IDLE (CEN/WEN are active low).
    localparam [33:0] IDLE = (34'b1 << 32) | (34'b1 << 31) |
                             (34'b1 << 19) | (34'b1 << 18);
    reg core_reset = 1;
    reg [33:0] inst = IDLE;
    reg inst_relu = 0;
    reg [31:0] xmem_data = 0;
    wire ofifo_s, ofifo_u;
    wire [127:0] sfp_s, sfp_u;
    core #(.ACT_UNSIGNED(0)) core_signed (
        .clk(clk), .reset(core_reset), .inst(inst), .inst_relu(inst_relu),
        .D_xmem(xmem_data), .ofifo_valid(ofifo_s), .sfp_out(sfp_s)
    );
    core #(.ACT_UNSIGNED(1)) core_unsigned (
        .clk(clk), .reset(core_reset), .inst(inst), .inst_relu(inst_relu),
        .D_xmem(xmem_data), .ofifo_valid(ofifo_u), .sfp_out(sfp_u)
    );

    // Isolated current corelet exercises the 16-bit boundary with arbitrary
    // external SRAM read words, including values not produced by this small layer.
    reg boundary_reset = 1, boundary_relu = 0;
    reg [33:0] boundary_inst = IDLE;
    reg [127:0] boundary_q = 0;
    wire [127:0] boundary_sfp;
    corelet boundary (
        .clk(clk), .reset(boundary_reset), .inst(boundary_inst), .inst_relu(boundary_relu),
        .xmem_q(32'b0), .pmem_q(boundary_q), .pmem_d(), .ofifo_valid(), .sfp_out(boundary_sfp)
    );

    integer bases [0:6];
    integer weights [0:7];
    integer src [0:7], dst [0:7];
    integer a_code, w_code, base_index, a_signed, w_signed;
    integer lane, slot, phase, pe_cases = 0, core_vectors = 0, sfu_values = 0;
    integer expected_s, expected_u, expected_lane, inject = 0;
    integer pe_file, core_file, sfu_file, wrap_file;
    integer wrap_src [0:7], wrap_dst [0:7], wrap_values = 0;
    string trace_prefix;
    longint signed wide_s, wide_u;
    reg [31:0] weight_word;
    reg [255:0] expected_vector_s, expected_vector_u, observed_s, observed_u;
    reg [33:0] instruction;
    reg signed [15:0] wrapped;

    task automatic tick(input reg [33:0] word, input reg [31:0] data, input reg relu);
        begin
            @(negedge clk);
            inst = word; xmem_data = data; inst_relu = relu;
            @(posedge clk); #1;
            if (ofifo_s !== ofifo_u) $fatal(1, "NUMERIC_MODE_VALID_DIFFERENCE");
        end
    endtask

    task automatic xwrite(input integer address, input reg [31:0] data);
        reg [33:0] word;
        begin
            word=IDLE; word[19]=0; word[18]=0; word[17:7]=address;
            tick(word, data, 0);
        end
    endtask

    task automatic l0_read(input integer address);
        reg [33:0] word;
        begin
            word=IDLE; word[19]=0; word[17:7]=address; word[2]=1;
            tick(word, 0, 0);
            tick(IDLE, 0, 0); // decoded L0 write captures the registered SRAM read
        end
    endtask

    task automatic pmem_read(input integer address);
        reg [33:0] word;
        begin
            word=IDLE; word[32]=0; word[30:20]=address;
            tick(word, 0, 0);
        end
    endtask

    task automatic execute_to_pmem;
        reg [33:0] word;
        integer guard;
        begin
            word=IDLE; word[1]=1; tick(word, 0, 0);
            guard=0;
            while (ofifo_s !== 1 || ofifo_u !== 1) begin
                tick(IDLE, 0, 0);
                guard=guard+1;
                if (guard>40) $fatal(1, "NUMERIC_CORE_OFIFO_TIMEOUT");
            end
            word=IDLE; word[6]=1; word[32]=0; word[31]=0;
            tick(word, 0, 0); // pop OFIFO and write pmem[0] at the same edge
            tick(IDLE, 0, 0);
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
                observed_s[32*c +: 32] = {{16{sfp_s[16*c+15]}}, sfp_s[16*c +: 16]};
                observed_u[32*c +: 32] = {{16{sfp_u[16*c+15]}}, sfp_u[16*c +: 16]};
            end
            if (observed_s !== expected_vector_s || observed_u !== expected_vector_u)
                $fatal(1, "NUMERIC_CORE_MISMATCH activation=%0d phase=%0d", activation_code, result_phase);
            $fdisplay(core_file, "%0d %0d %064h %064h", activation_code, result_phase, observed_s, observed_u);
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
        wrap_file = $fopen({trace_prefix, "wrap.trace.txt"}, "w");
        if (!pe_file || !core_file || !sfu_file || !wrap_file) $fatal(1, "NUMERIC_TRACE_OPEN_FAILED");
        bases[0]=0; bases[1]=1; bases[2]=-1; bases[3]=32'sh7fffffff;
        bases[4]=32'sh80000000; bases[5]=2147483600; bases[6]=-2147483600;
        weights[0]=-8; weights[1]=-1; weights[2]=0; weights[3]=1;
        weights[4]=7; weights[5]=-7; weights[6]=3; weights[7]=-3;
        src[0]=32'sh7fffffff; src[1]=32'sh80000000; src[2]=0; src[3]=-1;
        src[4]=1; src[5]=2147483646; src[6]=-2147483647; src[7]=12345678;
        dst[0]=1; dst[1]=-1; dst[2]=0; dst[3]=1;
        dst[4]=-1; dst[5]=2; dst[6]=-2; dst[7]=-12345678;
        wrap_src[0]=32767; wrap_src[1]=-32768; wrap_src[2]=32760; wrap_src[3]=-32760;
        wrap_src[4]=-10; wrap_src[5]=10; wrap_src[6]=0; wrap_src[7]=123;
        wrap_dst[0]=1; wrap_dst[1]=-1; wrap_dst[2]=20; wrap_dst[3]=-20;
        wrap_dst[4]=5; wrap_dst[5]=-20; wrap_dst[6]=0; wrap_dst[7]=-123;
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

        // Current public-port integration: xmem -> L0 -> PE -> OFIFO -> pmem -> SFU.
        // Reset per activation clears sfp; SRAM words used below are explicitly written.
        for (a_code=0; a_code<16; a_code=a_code+1) begin
            @(negedge clk); core_reset=1; inst=IDLE;
            repeat (2) @(posedge clk);
            @(negedge clk); core_reset=0;
            instruction=IDLE; instruction[32]=0; instruction[31]=0; instruction[30:20]=1;
            tick(instruction, 0, 0); // pmem[1] = zero from the reset sfp register
            for (slot=0; slot<8; slot=slot+1) begin
                for (lane=0; lane<8; lane=lane+1) weight_word[4*lane +: 4]=weights[slot];
                xwrite(1024+slot, weight_word);
                l0_read(1024+slot);
            end
            instruction=IDLE; instruction[0]=1;
            repeat (8) tick(instruction, 0, 0);
            tick(IDLE, 0, 0); // finish the delayed eighth weight shift
            for (lane=0; lane<8; lane=lane+1) weight_word[4*lane +: 4]=a_code[3:0];
            xwrite(128, weight_word);
            l0_read(128);
            execute_to_pmem;
            pmem_read(0);
            instruction=IDLE; instruction[33]=1;
            tick(instruction, 0, 0); check_core(a_code, 0);
            tick(instruction, 0, 0); check_core(a_code, 1);
            pmem_read(1);
            tick(instruction, 0, 1); check_core(a_code, 2);
            tick(IDLE, 0, 0);
        end

        // 16-bit corelet contract: sign extend inputs, add, wrap to 16 bits,
        // THEN apply ReLU. Independent lane pairs cover both overflow directions.
        for (phase=0; phase<3; phase=phase+1) begin
            @(negedge clk); boundary_reset=1; boundary_inst=IDLE;
            @(posedge clk); #1;
            @(negedge clk); boundary_reset=0;
            for (lane=0; lane<8; lane=lane+1) boundary_q[16*lane +: 16]=wrap_src[lane];
            boundary_inst=IDLE; boundary_inst[33]=1; boundary_relu=0;
            @(posedge clk); #1;
            if (phase != 0) begin
                @(negedge clk);
                for (lane=0; lane<8; lane=lane+1) boundary_q[16*lane +: 16]=wrap_dst[lane];
                boundary_relu=(phase == 2);
                @(posedge clk); #1;
            end
            for (lane=0; lane<8; lane=lane+1) begin
                wrapped=wrap_src[lane] + ((phase == 0) ? 0 : wrap_dst[lane]);
                if (phase == 2 && wrapped < 0) wrapped=0;
                if (boundary_sfp[16*lane +: 16] !== wrapped)
                    $fatal(1, "NUMERIC_WRAP16_MISMATCH phase=%0d lane=%0d", phase, lane);
                $fdisplay(wrap_file, "%0d %0d %04h", phase, lane, boundary_sfp[16*lane +: 16]);
                wrap_values=wrap_values+1;
            end
        end
        $fclose(pe_file); $fclose(core_file); $fclose(sfu_file); $fclose(wrap_file);
        $display("COURSE_NUMERIC_PASS pe_cases=%0d modes=2 core_vectors=%0d sfu_values=%0d wrap_values=%0d", pe_cases, core_vectors, sfu_values, wrap_values);
        $finish;
    end
endmodule
