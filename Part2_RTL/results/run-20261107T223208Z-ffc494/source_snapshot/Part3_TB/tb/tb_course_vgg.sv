`timescale 1ns/1ps
// Complete fixed-contract Cin8/Cout8 3x3 pad1 stride1 layer, via public ports.
// The vectors are true image activations; golden files are used ONLY to compare.
// L1: 0..71 weights, 72..(72+H*W-1) input, 254 zero padding.
// PSUM: 0..H*W-1 accumulators, 255 temporary partial. SRAM remains single-port.
module tb_course_vgg;
    reg clk=0;
    always #5 clk=~clk;
    reg rst=1, cmd_valid=0;
    reg [3:0] cmd=0;
    reg [10:0] cmd_addr=0, cmd_aux_addr=0;
    reg [2:0] cmd_slot=0;
    reg [255:0] cmd_data=0;
    wire cmd_ready, busy, done, error, rd_valid;
    wire [3:0] error_code;
    wire [255:0] rd_data;
    cmd_core #(.ACT_UNSIGNED(1)) dut (
        .clk(clk),.rst(rst),.cmd_valid(cmd_valid),.cmd_ready(cmd_ready),
        .cmd(cmd),.cmd_addr(cmd_addr),.cmd_aux_addr(cmd_aux_addr),
        .cmd_slot(cmd_slot),.cmd_data(cmd_data),.busy(busy),.done(done),
        .error(error),.error_code(error_code),.rd_valid(rd_valid),.rd_data(rd_data)
    );
    reg [31:0] input_words[0:181], weight_words[0:71];
    reg [255:0] expected_raw[0:181], expected_relu[0:181];
    reg [255:0] readback;
    integer height, width, pixels;
    integer cycles=0, commands=0, checked_raw=0, checked_relu=0;
    integer stage_commands[0:9], stage_cycles[0:9];
    integer first_compute, last_compute, input_count, weight_count;
    integer trace_fd, actual_fd, raw_fd;
    integer i, q, slot, y, x, iy, ix, addr, p, stage;
    integer inject_x=0, inject_z=0, skip_padding=0;
    string data_dir, prefix;
    // Observation only: sample the signals consumed at each rising edge,
    // before nonblocking updates. No counter or tap is synthesized into DUT.
    integer events_fd=0, monitor_cycle=0, active_macs, monitor_lane;
    wire [63:0] mac_enable;
    genvar mr, mc;
    generate
        for (mr=0;mr<8;mr=mr+1) begin: monitor_rows
            for (mc=0;mc<8;mc=mc+1) begin: monitor_cols
                assign mac_enable[8*mr+mc] =
                    dut.u_corelet.u_array.rows[mr].cols[mc].pe.step &&
                    !dut.u_corelet.u_array.rows[mr].cols[mc].pe.clear &&
                    dut.u_corelet.u_array.rows[mr].cols[mc].pe.act_valid_in &&
                    dut.u_corelet.u_array.rows[mr].cols[mc].pe.psum_valid_in;
            end
        end
    endgenerate
    always @(posedge clk) begin
        monitor_cycle=monitor_cycle+1;
        if (!rst && events_fd) begin
            active_macs=0;
            for (monitor_lane=0;monitor_lane<64;monitor_lane=monitor_lane+1) begin
                if (mac_enable[monitor_lane] === 1'bx) $fatal(1,"VGG_UNKNOWN_MONITOR");
                active_macs=active_macs+mac_enable[monitor_lane];
            end
            $fwrite(events_fd,"%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d,%0d\n",
                monitor_cycle,dut.u_corelet.state,dut.u_corelet.operation,cmd_valid,cmd_ready,
                dut.l1_en,dut.l1_we,dut.l1_addr,dut.psum_en,dut.psum_we,dut.psum_addr,
                dut.u_corelet.exec_start,dut.u_corelet.array_busy,dut.u_corelet.u_array.exec_cycle,
                dut.u_corelet.array_out_valid,dut.u_corelet.fifo_push,dut.u_corelet.fifo_pop,
                dut.u_corelet.fifo_count,active_macs);
        end
    end
    always @(posedge clk) begin
        cycles=cycles+1;
        if (cycles > 2000000) $fatal(1,"VGG_WATCHDOG");
    end

    task automatic read_words(input string name, input integer digits,
                              input integer count, input integer destination);
        integer fd, n, rc, j, ch;
        reg [255:0] value;
        string token;
        begin
            fd=$fopen({data_dir,"/",name},"r");
            if (!fd) $fatal(1,"VGG_FILE_MISSING %s",name);
            for (n=0;n<count;n=n+1) begin
                rc=$fscanf(fd,"%s",token);
                if (rc != 1) $fatal(1,"VGG_FILE_SHORT %s record=%0d",name,n);
                if (token.len() != digits) $fatal(1,"VGG_FILE_FORMAT %s record=%0d",name,n);
                for (j=0;j<token.len();j=j+1) begin
                    ch=token.getc(j);
                    if (!((ch>=48 && ch<=57)||(ch>=65 && ch<=70)||(ch>=97 && ch<=102)))
                        $fatal(1,"VGG_FILE_FORMAT %s record=%0d",name,n);
                end
                rc=$sscanf(token,"%h",value);
                if (rc != 1 || (^value) === 1'bx) $fatal(1,"VGG_FILE_FORMAT %s",name);
                case(destination)
                    0: input_words[n]=value[31:0];
                    1: weight_words[n]=value[31:0];
                    2: expected_raw[n]=value;
                    3: expected_relu[n]=value;
                    default: $fatal(1,"VGG_BAD_DESTINATION");
                endcase
            end
            rc=$fscanf(fd,"%s",token);
            if (rc != -1 && rc != 0) $fatal(1,"VGG_FILE_LONG %s",name);
            $fclose(fd);
        end
    endtask

    task automatic issue(input integer operation, input integer address,
                         input integer auxiliary, input integer weight_slot,
                         input reg [255:0] data, input integer phase);
        integer guard, accepted_cycle;
        begin
            @(negedge clk);
            if (cmd_ready !== 1 || busy !== 0) $fatal(1,"VGG_NOT_READY");
            cmd=operation; cmd_addr=address; cmd_aux_addr=auxiliary;
            cmd_slot=weight_slot; cmd_data=data; cmd_valid=1;
            @(posedge clk);
            if (cmd_ready !== 1) $fatal(1,"VGG_HANDSHAKE_FAILED");
            #1; // sample after the independent posedge cycle counter settles
            accepted_cycle=cycles;
            @(negedge clk); cmd_valid=0;
            guard=0;
            while (done !== 1) begin
                @(negedge clk); guard=guard+1;
                if (guard>200) $fatal(1,"VGG_COMMAND_TIMEOUT cmd=%0d",operation);
            end
            if ((^{error,error_code,rd_valid,busy,cmd_ready}) === 1'bx)
                $fatal(1,"VGG_UNKNOWN_CONTROL");
            if (error !== 0 || error_code !== 0 || busy !== 0 || cmd_ready !== 1)
                $fatal(1,"VGG_COMMAND_ERROR cmd=%0d code=%0d",operation,error_code);
            if (rd_valid !== (operation==10 || operation==2)) $fatal(1,"VGG_READ_VALID");
            readback=rd_data;
            if (rd_valid && (^readback) === 1'bx) $fatal(1,"VGG_UNKNOWN_OUTPUT");
            commands=commands+1;
            stage_commands[phase]=stage_commands[phase]+1;
            stage_cycles[phase]=stage_cycles[phase]+cycles-accepted_cycle+1;
            $fwrite(trace_fd,"%0d %0d %0d %0d %0d %0d %0d\n",commands,operation,address,auxiliary,phase,accepted_cycle,cycles);
        end
    endtask

    initial begin
        if (!$value$plusargs("DATA=%s",data_dir)) $fatal(1,"VGG_DATA_REQUIRED");
        if (!$value$plusargs("PREFIX=%s",prefix)) prefix="vgg";
        if (!$value$plusargs("HEIGHT=%d",height)) $fatal(1,"VGG_HEIGHT_REQUIRED");
        if (!$value$plusargs("WIDTH=%d",width)) $fatal(1,"VGG_WIDTH_REQUIRED");
        if (!$value$plusargs("INJECT_X=%d",inject_x)) inject_x=0;
        if (!$value$plusargs("INJECT_Z=%d",inject_z)) inject_z=0;
        if (!$value$plusargs("SKIP_PADDING=%d",skip_padding)) skip_padding=0;
        if (skip_padding!=0 && skip_padding!=1) $fatal(1,"VGG_BAD_SCHEDULE");
        pixels=height*width;
        if (height<1 || width<1 || pixels>182) $fatal(1,"VGG_CAPACITY");
        for (i=0;i<10;i=i+1) begin stage_commands[i]=0; stage_cycles[i]=0; end
        read_words("input.txt",8,pixels,0);
        read_words("weight.txt",8,72,1);
        read_words("raw_psum.txt",64,pixels,2);
        read_words("psum.txt",64,pixels,3);
        trace_fd=$fopen({prefix,".trace.txt"},"w");
        actual_fd=$fopen({prefix,".actual.txt"},"w");
        raw_fd=$fopen({prefix,".raw.txt"},"w");
        events_fd=$fopen({prefix,".events.csv"},"w");
        if (!trace_fd || !actual_fd || !raw_fd || !events_fd) $fatal(1,"VGG_OUTPUT_OPEN");
        $fwrite(events_fd,"cycle,state,operation,cmd_valid,cmd_ready,l1_en,l1_we,l1_addr,psum_en,psum_we,psum_addr,array_start,array_busy,exec_cycle,array_out_valid,fifo_push,fifo_pop,fifo_count,active_macs\n");
        repeat(4) @(negedge clk); rst=0;
        // Stage1: host emulates DRAM writes; data comes only from stimulus files.
        for (i=0;i<72;i=i+1) issue(1,i,0,0,{224'd0,weight_words[i]},1);
        for (i=0;i<pixels;i=i+1) issue(1,72+i,0,0,{224'd0,input_words[i]},1);
        issue(1,254,0,0,256'd0,1);
        first_compute=cycles;
        for (i=0;i<pixels;i=i+1) issue(11,i,0,0,256'd0,0);
        for(q=0;q<9;q=q+1) begin
            // Stage2: L1 -> L0 -> west-to-east PE weight registers.
            for(slot=0;slot<8;slot=slot+1) issue(3,8*q+slot,0,slot,256'd0,2);
            issue(4,0,0,0,256'd0,3);
            for(y=0;y<height;y=y+1) begin
                for(x=0;x<width;x=x+1) begin
                    iy=y+q/3-1; ix=x+q%3-1; p=y*width+x;
                    if(iy<0 || ix<0 || iy>=height || ix>=width) addr=254;
                    else addr=72+iy*width+ix;
                    // Optional host schedule: a zero-padded vector contributes
                    // exactly zero (za=zw=0, no bias). Keep the seven-stage
                    // baseline available; all retained commands are unchanged.
                    // No shorter waits, extra SRAM ports, or DUT bypass.
                    if (!skip_padding || addr!=254) begin
                        issue(5,addr,0,0,256'd0,4);
                        issue(6,0,0,0,256'd0,5);
                        issue(7,255,0,0,256'd0,6);
                        issue(8,255,p,0,256'd0,7);
                    end
                end
            end
        end
        for(p=0;p<pixels;p=p+1) begin
            issue(10,p,0,0,256'd0,9);
            $fwrite(raw_fd,"%064h\n",readback);
            if(readback !== expected_raw[p]) $fatal(1,"VGG_RAW_MISMATCH pixel=%0d expected=%064h actual=%064h",p,expected_raw[p],readback);
            checked_raw=checked_raw+8;
            issue(9,p,0,0,256'd0,8);
        end
        last_compute=cycles;
        for(p=0;p<pixels;p=p+1) begin
            issue(10,p,0,0,256'd0,9);
            // Observation-only fault injection, never changes DUT calculation.
            if(p==0 && inject_x!=0) readback[0]=1'bx;
            if(p==0 && inject_z!=0) readback[0]=1'bz;
            if((^readback) === 1'bx) $fatal(1,"VGG_UNKNOWN_OUTPUT");
            $fwrite(actual_fd,"%064h\n",readback);
            if(readback !== expected_relu[p]) $fatal(1,"VGG_RELU_MISMATCH pixel=%0d expected=%064h actual=%064h",p,expected_relu[p],readback);
            checked_relu=checked_relu+8;
        end
        $fclose(trace_fd); $fclose(actual_fd); $fclose(raw_fd); $fclose(events_fd);
        for(stage=0;stage<10;stage=stage+1)
            $display("VGG_STAGE id=%0d commands=%0d command_cycles=%0d",stage,stage_commands[stage],stage_cycles[stage]);
        $display("VGG_TB_PASS raw=%0d relu=%0d commands=%0d cycles=%0d compute_window=%0d",checked_raw,checked_relu,commands,cycles,last_compute-first_compute);
        $finish;
    end
endmodule
