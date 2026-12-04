`timescale 1ps/1ps

module single_ila_phase #(parameter OFFSET = 0)(output reg done);
    reg a_clk = 0, c_clk = 0, resetn = 0;
    reg arvalid = 0, rvalid = 0, ready = 1;
    wire seen_ar, seen_r, invalid;
    integer ar_count = 0, r_count = 0;
    time ar_edge, r_edge;

    initial begin
        #(1 + OFFSET);
        forever #5000 a_clk = !a_clk;
    end
    always #1111 c_clk = !c_clk;

    ramcal_single_events dut(
        .c_clk(c_clk), .c_resetn(resetn), .a_clk(a_clk),
        .arvalid(arvalid), .arready(1'b1), .rvalid(rvalid), .rready(ready), .rlast(1'b1),
        .seen_ar(seen_ar), .seen_r(seen_r), .invalid(invalid));

    always @(posedge c_clk) begin
        if (arvalid) ar_edge = $time;
        if (rvalid && ready) r_edge = $time;
    end

    // Sample on the ILA input edge. The common input pipe does not change A-C differences.
    always @(posedge a_clk) begin
        if (seen_ar) begin
            ar_count = ar_count + 1;
            if ($time - ar_edge < 22222 || $time - ar_edge > 32222)
                $fatal(1, "AR notification delay outside the ideal phase envelope, phase %0d", OFFSET);
        end
        if (seen_r) begin
            r_count = r_count + 1;
            if ($time - r_edge < 22222 || $time - r_edge > 32222)
                $fatal(1, "R notification delay outside the ideal phase envelope, phase %0d", OFFSET);
        end
    end

    initial begin
        done = 0;
        wait (glbl.GSR === 1'b0);
        repeat (20) @(negedge c_clk);
        resetn = 1;
        for (int i = 0; i < 4; i++) begin
            @(negedge c_clk);
            arvalid = 1;
            @(negedge c_clk);
            arvalid = 0;
            repeat (53 + i) @(negedge c_clk);
            rvalid = 1;
            @(negedge c_clk);
            rvalid = 0;
            repeat (17) @(negedge c_clk);
        end
        repeat (8) @(negedge a_clk);
        if (invalid || ar_count != 4 || r_count != 4)
            $fatal(1, "Missing, repeated or invalid notifications, phase %0d", OFFSET);
        @(negedge c_clk);
        rvalid = 1;
        ready = 0;
        @(negedge c_clk);
        rvalid = 0;
        repeat (8) @(negedge a_clk);
        if (!invalid || r_count != 4)
            $fatal(1, "Stalled C response was not rejected, phase %0d", OFFSET);
        done = 1;
    end
endmodule

module events_tb;
    wire [39:0] done;
    for (genvar phase = 0; phase < 40; phase++) begin : sweep
        single_ila_phase #(.OFFSET(250 * phase)) test_phase(done[phase]);
    end
    initial begin
        wait (&done);
        $display("PASS single-ILA AR/R phase sweep");
        $finish;
    end
    initial begin
        #2000000;
        $fatal(1, "Phase sweep timeout");
    end
endmodule
