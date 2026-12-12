`timescale 1ps/1ps
// Reproduce a poisoned continuous sampler after a host-style BO prefill.
module prefill_events_tb;
    reg a_clk = 0, c_clk = 0, resetn = 0, valid = 0;
    wire marker, frame, data0, data1, invalid;
    always #5000 a_clk = !a_clk;
    always #1666 c_clk = !c_clk;
    ramcal_suite_events dut(
        .c_clk(c_clk), .c_resetn(resetn), .a_clk(a_clk),
        .arvalid(1'b0), .arready(1'b1), .rvalid(1'b0), .rready(1'b1), .rlast(1'b1),
        .awvalid(1'b0), .awready(1'b1), .wvalid(valid), .wready(1'b1), .wlast(1'b1),
        .bvalid(1'b0), .bready(1'b1),
        .marker(marker), .frame(frame), .data0(data0), .data1(data1), .invalid(invalid));
    initial begin
        #200000000;
        $fatal(1, "Prefill simulation watchdog");
    end
    initial begin
        repeat (20) @(negedge c_clk);
        resetn = 1;
        wait(dut.ready_c);
        repeat (20) @(negedge c_clk);
        if (invalid) $fatal(1, "Unexpected error before prefill");
        valid = 1;
        repeat (300) @(negedge c_clk);
        valid = 0;
        repeat (3000) @(negedge a_clk);
        if (!dut.empty || !invalid)
            $fatal(1, "Expected drained FIFO with sticky invalid from prefill");
        // Quiet benchmark-sized traffic cannot clear the historical flag.
        valid = 1;
        @(negedge c_clk) valid = 0;
        repeat (100) @(negedge a_clk);
        if (!invalid) $fatal(1, "Historical error unexpectedly cleared");
        $display("PASS reproduced continuous sampler: prefill overflow remains sticky after FIFO drain");
        $finish;
    end
endmodule
