`timescale 1ps/1ps
// Simulation stand-in for the hardware VIO output register.
module ramcal_sampler_control(input clk, input [3:0] probe_in0, output probe_out0);
    reg arm = 0;
    assign probe_out0 = arm;
endmodule

module rearm_events_tb;
    reg a_clk = 0, c_clk = 0, resetn = 0;
    reg valid = 0;
    wire marker, frame, data0, data1, invalid;
    always #5000 a_clk = !a_clk;
    always #1666 c_clk = !c_clk;
    ramcal_suite_events #(.REARM(1)) dut(
        .c_clk(c_clk), .c_resetn(resetn), .a_clk(a_clk),
        .arvalid(1'b0), .arready(1'b1), .rvalid(1'b0), .rready(1'b1), .rlast(1'b1),
        .awvalid(1'b0), .awready(1'b1), .wvalid(valid), .wready(1'b1), .wlast(1'b1),
        .bvalid(1'b0), .bready(1'b1),
        .marker(marker), .frame(frame), .data0(data0), .data1(data1), .invalid(invalid));
    integer received = 0, symbols = 0;
    reg [25:0] packet = 0;
    always @(posedge a_clk) begin
        if (!dut.armed_a) begin
            symbols = 0;
        end else if (frame) begin
            symbols = 1;
            packet[1:0] = {data1, data0};
        end else if (symbols != 0) begin
            packet[(symbols * 2) +: 2] = {data1, data0};
            symbols++;
            if (symbols == 13) begin
                symbols = 0;
                if (packet[20:16] != 0) begin
                    if (packet[22:16] != 7'b1001000)
                        $fatal(1, "Unexpected accepted channel or WLAST");
                    received++;
                end
            end
        end
    end
    task disarm;
        @(negedge c_clk) dut.rearm_control.control.arm = 0;
        repeat (100) @(negedge a_clk);
        if (invalid || dut.errors || dut.startup || !dut.empty)
            $fatal(1, "Disarm did not clear FIFO and errors");
    endtask
    task arm;
        @(negedge c_clk) dut.rearm_control.control.arm = 1;
        wait(dut.ready_c);
        repeat (10) @(negedge c_clk);
        if (dut.errors || invalid) $fatal(1, "Clean arm failed");
    endtask
    initial begin
        #200000000;
        $fatal(1, "Rearm simulation watchdog");
    end
    initial begin
        repeat (20) @(negedge c_clk);
        resetn = 1;
        // A BO transfer larger than FIFO depth occurs before each epoch.
        valid = 1;
        repeat (2000) @(negedge c_clk);
        valid = 0;
        disarm();
        arm();
        repeat (4) begin
            @(negedge c_clk) valid = 1;
            @(negedge c_clk) valid = 0;
            repeat (40) @(negedge a_clk);
        end
        if (received != 4 || invalid || dut.errors)
            $fatal(1, "First clean epoch lost benchmark events");
        // Controller reset remains visible throughout the armed epoch.
        @(negedge c_clk) resetn = 0;
        repeat (30) @(negedge a_clk);
        if (dut.errors != 4 || !invalid) $fatal(1, "Reset cause was not retained");
        resetn = 1;
        disarm();
        arm();
        // Armed bulk traffic must still report real overflow.
        valid = 1;
        repeat (300) @(negedge c_clk);
        valid = 0;
        repeat (30) @(negedge a_clk);
        if (!dut.errors[1] || !invalid) $fatal(1, "Overflow was not detected");
        disarm();
        // Traffic during FIFO startup is independently diagnosed.
        @(negedge c_clk) begin
            dut.rearm_control.control.arm = 1;
            valid = 1;
        end
        repeat (2) @(negedge c_clk);
        valid = 0;
        repeat (30) @(negedge a_clk);
        if (!dut.errors[0] || !invalid) $fatal(1, "Startup loss was not detected");
        disarm();
        received = 0;
        arm();
        @(negedge c_clk) valid = 1;
        @(negedge c_clk) valid = 0;
        repeat (60) @(negedge a_clk);
        if (received != 1 || invalid || dut.errors)
            $fatal(1, "Second clean epoch contains stale or missing events");
        $display("PASS rearmed DDR suite: prefill, clean epochs, reset, overflow and startup");
        $finish;
    end
endmodule
