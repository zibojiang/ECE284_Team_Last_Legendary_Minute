`timescale 1ns/1ps
// Public-port integration tests. Golden MACs are scalar integer expressions,
// independent of PE pipeline timing and SRAM implementation hierarchy.
module tb_part2_integration;
    reg clk = 0;
    always #5 clk = ~clk;
    reg rst = 1, cmd_valid = 0;
    reg [3:0] cmd = 0;
    reg [10:0] cmd_addr = 0, cmd_aux_addr = 0;
    reg [2:0] cmd_slot = 0;
    reg [255:0] cmd_data = 0;
    wire cmd_ready, busy, done, error, rd_valid;
    wire [3:0] error_code;
    wire [255:0] rd_data;
    cmd_core #(.ACT_UNSIGNED(1)) dut (
        .clk(clk), .rst(rst), .cmd_valid(cmd_valid), .cmd_ready(cmd_ready),
        .cmd(cmd), .cmd_addr(cmd_addr), .cmd_aux_addr(cmd_aux_addr),
        .cmd_slot(cmd_slot), .cmd_data(cmd_data), .busy(busy), .done(done),
        .error(error), .error_code(error_code), .rd_valid(rd_valid), .rd_data(rd_data)
    );
    integer addresses [0:5];
    integer activation [0:7];
    integer sums [0:7];
    integer early_relu_sums [0:7];
    reg [31:0] words [0:5];
    reg [255:0] bank_words [0:5];
    reg [255:0] readback, wanted, accumulator, relu_result, sentinel;
    reg [31:0] packed_activation, packed_weight;
    integer i, lane, slot, q, input_lane, value, differing_relu;
    integer checks=0, vectors=0, commands=0, kernel_vectors=0;
    integer cycles=0, inject=0;

    always @(posedge clk) begin
        cycles=cycles+1;
        if (cycles>50000) $fatal(1,"PART2_CORE_WATCHDOG");
    end

    function automatic integer weight(input integer offset,
                                      input integer output_channel,
                                      input integer input_channel);
        begin
            if (offset==0) weight=-7;
            else if (offset==1) weight=7;
            else weight=((offset*3 + output_channel*5 + input_channel*2)%15)-7;
        end
    endfunction

    function automatic [255:0] bank_pattern(input integer address);
        integer c;
        reg [31:0] word;
        begin
            for (c=0; c<8; c=c+1) begin
                word=32'ha5130000 ^ (address*32'h101) ^ (c*32'h11010011);
                bank_pattern[32*c +:32]=word;
            end
        end
    endfunction

    task automatic reset_core;
        begin
            @(negedge clk); rst=1; cmd_valid=0;
            repeat(3) @(negedge clk);
            if (cmd_ready!==0 || busy!==0 || done!==0 || error!==0 || error_code!==0 || rd_valid!==0)
                $fatal(1,"PART2_CORE_RESET_CONTROL");
            checks=checks+1;
            rst=0;
            #1;
            if (cmd_ready!==1) $fatal(1,"PART2_CORE_RESET_RELEASE");
            checks=checks+1;
        end
    endtask

    task automatic issue(input integer operation, input integer address,
                         input integer auxiliary, input integer weight_slot,
                         input reg [255:0] data, input integer expected_error_code);
        integer guard;
        reg expect_read;
        begin
            @(negedge clk);
            if (cmd_ready!==1 || busy!==0 || done!==0 || rd_valid!==0)
                $fatal(1,"PART2_CORE_IDLE_OR_PULSE_CONTRACT op=%0d",operation);
            cmd=operation; cmd_addr=address; cmd_aux_addr=auxiliary;
            cmd_slot=weight_slot; cmd_data=data; cmd_valid=1;
            @(posedge clk);
            if (cmd_ready!==1) $fatal(1,"PART2_CORE_COMMAND_NOT_ACCEPTED");
            #1;
            if (busy!==1 || cmd_ready!==0) $fatal(1,"PART2_CORE_BUSY_HANDSHAKE");
            @(negedge clk); cmd_valid=0;
            guard=0;
            while (done!==1) begin
                @(negedge clk); guard=guard+1;
                if (guard>100) $fatal(1,"PART2_CORE_COMMAND_TIMEOUT op=%0d",operation);
            end
            if (busy!==0 || cmd_ready!==1) $fatal(1,"PART2_CORE_COMPLETION_HANDSHAKE");
            if (error !== (expected_error_code!=0) || error_code !== expected_error_code[3:0])
                $fatal(1,"PART2_CORE_ERROR_STATUS op=%0d got=%0d/%0d expected=%0d",
                       operation,error,error_code,expected_error_code);
            expect_read=(operation==2 || operation==10);
            if (rd_valid!==expect_read) $fatal(1,"PART2_CORE_READ_VALID op=%0d",operation);
            readback=rd_data;
            if (expect_read && (^readback)===1'bx) $fatal(1,"PART2_CORE_UNKNOWN_READ op=%0d",operation);
            checks=checks+4;
            commands=commands+1;
        end
    endtask

    task automatic check_vector(input reg [255:0] expected, input integer tag);
        integer c;
        begin
            for (c=0; c<8; c=c+1) begin
                if (readback[32*c +:32] !== expected[32*c +:32])
                    $fatal(1,"PART2_CORE_VECTOR_MISMATCH tag=%0d lane=%0d got=%08h expected=%08h",
                           tag,c,readback[32*c +:32],expected[32*c +:32]);
                checks=checks+1;
            end
            vectors=vectors+1;
        end
    endtask

    task automatic load_kernel(input integer offset);
        integer s;
        begin
            for (s=0;s<8;s=s+1) issue(3,1024+8*offset+s,0,s,256'b0,0);
            issue(4,0,0,0,256'b0,0);
        end
    endtask

    initial begin
        if (!$value$plusargs("INJECT_EXPECTED_ERROR=%d",inject)) inject=0;
        addresses[0]=0; addresses[1]=255; addresses[2]=256;
        addresses[3]=1023; addresses[4]=1024; addresses[5]=2047;
        activation[0]=15; activation[1]=0; activation[2]=1; activation[3]=2;
        activation[4]=3; activation[5]=7; activation[6]=8; activation[7]=14;
        reset_core();

        // Full-depth read/write through both public scratchpad command paths.
        for (i=0;i<6;i=i+1) begin
            words[i]=32'h93a50000 ^ (addresses[i]*32'h101) ^ i;
            bank_words[i]=bank_pattern(addresses[i]);
            issue(1,addresses[i],0,0,{224'b0,words[i]},0);
            issue(11,addresses[i],0,0,bank_words[i],0);
        end
        for (i=0;i<6;i=i+1) begin
            issue(2,addresses[i],0,0,256'b0,0);
            if (readback !== {224'b0,words[i]}) $fatal(1,"PART2_CORE_L1_ADDRESS_ALIAS address=%0d",addresses[i]);
            checks=checks+1;
            issue(10,addresses[i],0,0,256'b0,0);
            check_vector(bank_words[i],addresses[i]);
        end

        // Reset after dispatch, before the pending L1 write edge. Existing SRAM
        // words must survive and the aborted write must not update address 1024.
        @(negedge clk);
        cmd=1; cmd_addr=1024; cmd_aux_addr=0; cmd_slot=0;
        cmd_data=256'hbad0bad0; cmd_valid=1;
        @(posedge clk); #1;
        if (busy!==1) $fatal(1,"PART2_CORE_ABORT_COMMAND_NOT_ACCEPTED");
        @(negedge clk); cmd_valid=0;
        @(posedge clk); #1;
        @(negedge clk); rst=1;
        repeat(3) @(negedge clk);
        rst=0;
        issue(2,1024,0,0,256'b0,0);
        if (readback !== {224'b0,words[4]}) $fatal(1,"PART2_CORE_RESET_ABORT_CHANGED_SRAM");
        checks=checks+1;
        issue(10,2047,0,0,256'b0,0);
        check_vector(bank_words[5],2047);

        // An accepted command has its fields latched: changing host address/data
        // after the handshake must not redirect the in-flight operation.
        @(negedge clk);
        cmd=1; cmd_addr=1536; cmd_data=256'h13579bdf; cmd_valid=1;
        @(posedge clk); #1;
        @(negedge clk); cmd_valid=0; cmd_addr=1537; cmd_data=256'h2468ace0;
        while (done!==1) @(negedge clk);
        issue(2,1536,0,0,256'b0,0);
        if (readback!==256'h13579bdf) $fatal(1,"PART2_CORE_COMMAND_FIELDS_NOT_LATCHED");
        checks=checks+1;

        // A synthetic constant 3x3 input patch exercises all nine kernel offsets.
        // Every offset uses all eight input lanes; q>=2 has nonuniform weights
        // across both dimensions, exposing reversed columns or lane swaps.
        packed_activation=0;
        for (lane=0;lane<8;lane=lane+1) begin
            packed_activation[4*lane +:4]=activation[lane];
            sums[lane]=0; early_relu_sums[lane]=0;
        end
        issue(1,2047,0,0,{224'b0,packed_activation},0);
        issue(11,1024,0,0,256'b0,0);
        sentinel=bank_pattern(9876);
        issue(11,0,0,0,sentinel,0);
        for (q=0;q<9;q=q+1) begin
            for (slot=0;slot<8;slot=slot+1) begin
                packed_weight=0;
                for (input_lane=0;input_lane<8;input_lane=input_lane+1) begin
                    value=weight(q,7-slot,input_lane);
                    packed_weight[4*input_lane +:4]=value[3:0];
                end
                issue(1,1024+8*q+slot,0,0,{224'b0,packed_weight},0);
            end
            load_kernel(q);
            wanted=0; accumulator=0;
            for (lane=0;lane<8;lane=lane+1) begin
                value=0;
                for (input_lane=0;input_lane<8;input_lane=input_lane+1)
                    value=value+activation[input_lane]*weight(q,lane,input_lane);
                wanted[32*lane +:32]=value;
                sums[lane]=sums[lane]+value;
                if (value>0) early_relu_sums[lane]=early_relu_sums[lane]+value;
                accumulator[32*lane +:32]=sums[lane];
            end
            issue(5,2047,0,0,256'b0,0);
            issue(6,0,0,0,256'b0,0);
            issue(7,2047,0,0,256'b0,0);
            issue(10,2047,0,0,256'b0,0);
            if (inject && q==0) begin
                wanted[0]=~wanted[0];
                $display("PART2_CORE_INJECTED_EXPECTED_ERROR");
            end
            check_vector(wanted,100+q);
            kernel_vectors=kernel_vectors+1;
            issue(8,2047,1024,0,256'b0,0);
            issue(10,1024,0,0,256'b0,0);
            check_vector(accumulator,200+q);
        end
        differing_relu=0; relu_result=0;
        for (lane=0;lane<8;lane=lane+1) begin
            value=sums[lane]>0 ? sums[lane] : 0;
            relu_result[32*lane +:32]=value;
            if (value!=early_relu_sums[lane]) differing_relu=differing_relu+1;
        end
        if (differing_relu==0) $fatal(1,"PART2_CORE_BAD_TEST_RELU_ORDER_NOT_DISTINGUISHED");
        issue(9,1024,0,0,256'b0,0);
        issue(10,1024,0,0,256'b0,0);
        check_vector(relu_result,300);
        issue(10,0,0,0,256'b0,0);
        check_vector(sentinel,301);

        // EXEC consumes the activation. Reuse without LOAD_ACT must be rejected.
        issue(6,0,0,0,256'b0,2);
        issue(0,0,0,0,256'b0,2); // first error remains sticky, even for invalid op
        reset_core();
        issue(6,0,0,0,256'b0,2); // reset invalidates weights and activation
        reset_core();
        issue(0,0,0,0,256'b0,1);
        issue(2,2047,0,0,256'b0,1); // valid commands retain the first error status
        if (readback!=={224'b0,packed_activation}) $fatal(1,"PART2_CORE_RESET_LOST_L1");
        checks=checks+1;
        reset_core();

        // Two queued vectors must survive a rejected third execution, in order.
        load_kernel(0);
        issue(1,2046,0,0,256'h11111111,0);
        issue(1,2045,0,0,256'hffffffff,0);
        issue(5,2046,0,0,256'b0,0); issue(6,0,0,0,256'b0,0);
        issue(5,2045,0,0,256'b0,0); issue(6,0,0,0,256'b0,0);
        issue(5,2047,0,0,256'b0,0); issue(6,0,0,0,256'b0,3);
        issue(7,2046,0,0,256'b0,3);
        issue(10,2046,0,0,256'b0,3);
        for (lane=0;lane<8;lane=lane+1) wanted[32*lane +:32]=-56;
        check_vector(wanted,400);
        issue(7,2047,0,0,256'b0,3);
        issue(10,2047,0,0,256'b0,3);
        for (lane=0;lane<8;lane=lane+1) wanted[32*lane +:32]=-840;
        check_vector(wanted,401);
        sentinel=bank_pattern(5432);
        issue(11,2045,0,0,sentinel,3);
        issue(7,2045,0,0,256'b0,3); // empty rejection cannot overwrite psum SRAM
        issue(10,2045,0,0,256'b0,3);
        check_vector(sentinel,402);
        reset_core();
        issue(7,2045,0,0,256'b0,2); // independently verify empty error code
        reset_core();
        issue(10,2045,0,0,256'b0,0);
        check_vector(sentinel,403);

        $display("PART2_CORE_PASS vectors=%0d checks=%0d commands=%0d kernel_vectors=%0d relu_order_lanes=%0d cycles=%0d",
                 vectors,checks,commands,kernel_vectors,differing_relu,cycles);
        $finish;
    end
endmodule
