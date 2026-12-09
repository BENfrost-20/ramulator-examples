`timescale 1ps/1ps

module timestamps_tb;
    reg a_clk = 0, c_clk = 0, resetn = 0;
    reg arvalid = 0, rvalid = 0;
    wire marker, frame, data0, data1, invalid;
    always #5000 a_clk = !a_clk;
    always #1111 c_clk = !c_clk;
    ramcal_timestamp_events dut(
        .c_clk(c_clk), .c_resetn(resetn), .a_clk(a_clk),
        .arvalid(arvalid), .arready(1'b1), .rvalid(rvalid), .rready(1'b1), .rlast(1'b1),
        .marker(marker), .frame(frame), .data0(data0), .data1(data1), .invalid(invalid)
    );

    reg previous = 0;
    reg [15:0] native_cycle = 0;
    reg [15:0] ar_cycles[4], r_cycles[4], marker_cycles[8];
    integer ar_sent = 0, r_sent = 0, marker_sent = 0;
    integer ar_received = 0, r_received = 0, marker_received = 1;
    always @(posedge c_clk) begin
        native_cycle <= native_cycle + 1'b1;
        if (arvalid) begin
            ar_cycles[ar_sent] = native_cycle;
            ar_sent++;
        end
        if (rvalid) begin
            r_cycles[r_sent] = native_cycle;
            r_sent++;
        end
        if (marker != previous) begin
            marker_cycles[marker_sent] = native_cycle;
            marker_sent++;
        end
        previous = marker;
    end

    reg [19:0] packet = 0;
    reg [15:0] recorded_marker_cycle;
    integer symbols = 0;
    always @(posedge a_clk) begin
        if (invalid) $fatal(1, "Timestamp sampler flagged a valid repeat sequence");
        if (frame) begin
            if (symbols != 0) $fatal(1, "Overlapping frames");
            symbols = 1;
            packet[1:0] = {data1, data0};
        end else if (symbols != 0) begin
            packet[(symbols * 2) +: 2] = {data1, data0};
            symbols++;
            if (symbols == 10) begin
                symbols = 0;
                if (packet[16]) begin
                    if (ar_received >= ar_sent || packet[15:0] != ar_cycles[ar_received])
                        $fatal(1, "Wrong native AR cycle");
                    ar_received++;
                end
                if (packet[17]) begin
                    if (r_received >= r_sent || packet[15:0] != r_cycles[r_received])
                        $fatal(1, "Wrong native R cycle");
                    r_received++;
                end
                if (packet[18]) begin
                    recorded_marker_cycle = packet[15:0] - 16'd2;
                    if (marker_received >= marker_sent || recorded_marker_cycle != marker_cycles[marker_received])
                        $fatal(1, "Wrong first-stage marker cycle");
                    marker_received++;
                end
            end
        end
    end

    initial begin
        repeat (20) @(negedge c_clk);
        resetn = 1;
        repeat (480) @(negedge a_clk);
        for (int i = 0; i < 4; i++) begin
            @(negedge c_clk);
            arvalid = 1;
            @(negedge c_clk);
            arvalid = 0;
            repeat (53 + i) @(negedge c_clk);
            rvalid = 1;
            @(negedge c_clk);
            rvalid = 0;
            repeat (55) @(negedge c_clk);
        end
        repeat (475) @(negedge a_clk);
        if (ar_received != 4 || r_received != 4 || marker_received < 4 || marker_received != marker_sent)
            $fatal(1, "Wrong number of read or marker timestamps");
        $display("PASS native C timestamps and first-stage markers");
        $finish;
    end
endmodule
