`timescale 1ns/1ps
// Check the actual HW7 address-register SRAM contract through the bank wrapper.
// This is not a model-trained-data test. All expected words are generated here.
module tb_hw7_sram;
    reg clk = 0;
    always #5 clk = ~clk;
    reg en = 0, we = 0;
    reg [10:0] addr = 0;
    reg [255:0] wdata = 0;
    wire [31:0] q32;
    wire [255:0] q256;
    course_sram #(.WIDTH(32), .ADDR_W(11)) narrow (
        .clk(clk), .en(en), .we(we), .addr(addr), .wdata(wdata[31:0]), .rdata(q32)
    );
    course_sram #(.WIDTH(256), .ADDR_W(11)) banks (
        .clk(clk), .en(en), .we(we), .addr(addr), .wdata(wdata), .rdata(q256)
    );
    integer addresses [0:5];
    reg [255:0] expected [0:5];
    reg [255:0] held, replacement;
    integer i, checks = 0, inject = 0;

    function automatic [255:0] pattern(input integer seed);
        integer lane;
        reg [31:0] value;
        begin
            for (lane=0; lane<8; lane=lane+1) begin
                value = 32'h12345678 ^ (seed * 32'h00010203) ^ (lane * 32'h10203041);
                pattern[32*lane +: 32] = value;
            end
        end
    endfunction

    task automatic expect_word(input reg [255:0] want, input integer address);
        integer lane;
        begin
            if (q32 !== want[31:0])
                $fatal(1, "PART2_SRAM_NARROW_MISMATCH address=%0d got=%08h want=%08h", address, q32, want[31:0]);
            checks = checks + 1;
            for (lane=0; lane<8; lane=lane+1) begin
                if (q256[32*lane +: 32] !== want[32*lane +: 32])
                    $fatal(1, "PART2_SRAM_BANK_MISMATCH address=%0d bank=%0d got=%08h want=%08h",
                           address, lane, q256[32*lane +: 32], want[32*lane +: 32]);
                checks = checks + 1;
            end
        end
    endtask

    task automatic write_word(input integer address, input reg [255:0] value);
        begin
            @(negedge clk); en=1; we=1; addr=address; wdata=value;
            @(posedge clk); #1;
        end
    endtask

    task automatic read_word(input integer address, input reg [255:0] want);
        reg [255:0] previous_wide;
        reg [31:0] previous_narrow;
        begin
            @(negedge clk);
            previous_wide=q256; previous_narrow=q32;
            en=1; we=0; addr=address;
            #1;
            // Changing A before the rising edge must not change the selected word.
            if (q256 !== previous_wide || q32 !== previous_narrow)
                $fatal(1, "PART2_SRAM_READ_ADDRESS_NOT_CLOCKED address=%0d", address);
            checks=checks+1;
            @(posedge clk); #1;
            expect_word(want, address);
        end
    endtask

    initial begin
        #10000;
        $fatal(1, "PART2_SRAM_WATCHDOG");
    end

    initial begin
        if (!$value$plusargs("INJECT_EXPECTED_ERROR=%d",inject)) inject=0;
        addresses[0]=0; addresses[1]=255; addresses[2]=256;
        addresses[3]=1023; addresses[4]=1024; addresses[5]=2047;
        #1;
        if ((^q32) !== 1'bx || (^q256) !== 1'bx)
            $fatal(1, "PART2_SRAM_UNINITIALIZED_DATA_UNEXPECTEDLY_KNOWN");
        checks=checks+1;
        for (i=0; i<6; i=i+1) begin
            expected[i]=pattern(addresses[i]+1);
            write_word(addresses[i], expected[i]);
        end
        if (inject) begin
            expected[0][0]=~expected[0][0];
            $display("PART2_SRAM_INJECTED_EXPECTED_ERROR");
        end
        // Re-read all words after every write: catches truncated address aliases.
        for (i=0; i<6; i=i+1) read_word(addresses[i], expected[i]);
        for (i=5; i>=0; i=i-1) read_word(addresses[i], expected[i]);

        // CEN must block both writes and address capture.
        held=expected[0];
        @(negedge clk); en=0; we=1; addr=1024; wdata=256'hdeadbeef;
        repeat (2) begin @(posedge clk); #1; expect_word(held,0); end
        read_word(1024,expected[4]);
        @(negedge clk); en=0; we=0; addr=255;
        repeat (2) begin @(posedge clk); #1; expect_word(expected[4],1024); end

        // HW7 Q is memory[registered_read_address], not a registered data word.
        // Writing the selected word changes Q immediately after this rising edge.
        replacement=pattern(7777);
        write_word(1024,replacement);
        expect_word(replacement,1024);
        expected[4]=replacement;

        // A write to a different word leaves the registered read address alone.
        replacement=pattern(8888);
        write_word(2047,replacement);
        expect_word(expected[4],1024);
        expected[5]=replacement;
        @(negedge clk); en=0; we=0;
        repeat (2) begin @(posedge clk); #1; expect_word(expected[4],1024); end
        for (i=0; i<6; i=i+1) read_word(addresses[i],expected[i]);
        $display("PART2_SRAM_PASS checks=%0d addresses=6 banks=8 depth=2048",checks);
        $finish;
    end
endmodule
