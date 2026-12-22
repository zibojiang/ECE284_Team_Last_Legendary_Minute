`timescale 1ns/1ps
`default_nettype none
// Only the selector is instantiated. The harness replays observed grant
// levels for the duration of the action chosen before each request.
module selector_tb;
    reg clk=0, reset=0, sample=0, grant=0, finish=0;
    reg [1:0] mode=0;
    wire use_two, confirmed;
    wire [9:0] last_peak;
    grant_selector dut(.clk(clk),.reset(reset),.sample(sample),.grant(grant),
        .finish(finish),.mode(mode),.use_two(use_two),.confirmed(confirmed),.last_peak(last_peak));

    task pulse;
        begin #4; clk=1; #5; clk=0; end
    endtask
    task clear_history;
        begin
            reset=1; sample=0; finish=0; pulse; reset=0;
            if ({confirmed,last_peak,use_two} !== 12'b0) $fatal(1,"reset failure");
        end
    endtask
    task publish;
        begin sample=0; finish=1; pulse; finish=0; end
    endtask
    task observe_peak;
        input integer width;
        begin
            sample=1;
            repeat(2) begin
                grant=0; pulse;
                grant=1; repeat(width) pulse;
            end
            publish;
        end
    endtask
    task check_boundary;
        input integer layer, cutoff;
        begin
            mode=layer; clear_history;
            observe_peak(cutoff);
            if (confirmed!==0 || use_two!==0 || last_peak!==cutoff) $fatal(1,"cold start");
            observe_peak(cutoff);
            if (confirmed!==1 || use_two!==1) $fatal(1,"threshold");
            mode=3; #1;
            if (use_two!==0) $fatal(1,"unknown mode");
            mode=layer;
            observe_peak(cutoff+1);
            if (confirmed!==0 || use_two!==0) $fatal(1,"stale confirmation");
            observe_peak(cutoff+1);
            if (confirmed!==1 || use_two!==0) $fatal(1,"above threshold");
        end
    endtask
    integer fd, status, seq, job, layer, width, phase, two, four;
    integer count=0, t, n, duration, old_peak, prior_confirmed;
    initial begin
        check_boundary(0,91); check_boundary(1,155); check_boundary(2,539);
        observe_peak(1200); observe_peak(1200);
        if (last_peak!==1023 || use_two!==0) $fatal(1,"peak saturation");
        // A stream starting high has no rising edge at the first sample.
        sample=1; grant=1; repeat(8) pulse;
        grant=0; pulse; grant=1; pulse; publish;
        if (last_peak!==0 || confirmed!==0) $fatal(1,"invalid observation");
        fd=$fopen("stimulus.txt","r");
        if (!fd) $fatal(1,"no input");
        while (!$feof(fd)) begin
            status=$fscanf(fd,"%d %d %d %d %d %d %d\n",seq,job,layer,width,phase,two,four);
            if (status==7) begin
                if (job==0) clear_history;
                mode=layer; #1;
                if ((^{confirmed,last_peak,use_two})===1'bx) $fatal(1,"unknown decision");
                old_peak=last_peak; prior_confirmed=confirmed;
                n=use_two ? 2 : 4;
                duration=use_two ? two : four;
                sample=1;
                for (t=0;t<duration-1;t=t+1) begin
                    grant=((t+phase)%(4*width))<width;
                    pulse;
                    if (last_peak!==old_peak || confirmed!==prior_confirmed)
                        $fatal(1,"history changed during request");
                end
                publish;
                $display("DECISION %0d %0d %0d %0d %0d %0d",seq,job,n,old_peak,prior_confirmed,last_peak);
                count=count+1;
            end else if (status!=-1) $fatal(1,"bad stimulus");
        end
        $fclose(fd);
        $display("PASS selector jobs=%0d",count);
        $finish;
    end
endmodule
`default_nettype wire
