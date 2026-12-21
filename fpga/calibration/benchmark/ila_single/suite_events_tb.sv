`timescale 1ps/1ps

module suite_events_tb;
    reg a_clk = 0, c_clk = 0, resetn = 0;
    reg [4:0] valid = 0, ready = 5'b11111;
    reg rlast = 0, wlast = 0;
    wire marker, frame, data0, data1, invalid;
    always #5000 a_clk = !a_clk;
    always #1111 c_clk = !c_clk;
    ramcal_suite_events dut(
        .c_clk(c_clk), .c_resetn(resetn), .a_clk(a_clk),
        .arvalid(valid[0]), .arready(ready[0]), .rvalid(valid[1]), .rready(ready[1]),
        .rlast(rlast), .awvalid(valid[2]), .awready(ready[2]), .wvalid(valid[3]),
        .wready(ready[3]), .wlast(wlast), .bvalid(valid[4]), .bready(ready[4]),
        .marker(marker), .frame(frame), .data0(data0), .data1(data1), .invalid(invalid)
    );

    reg [15:0] native_cycle = 0;
    wire [4:0] accepted = valid & ready;
    reg [22:0] expected [0:7];
    integer sent = 0, received = 0, marker_count = 0;
    always @(posedge c_clk) begin
        native_cycle <= native_cycle + 1'b1;
        if (resetn && accepted != 0) begin
            expected[sent] = {wlast && accepted[3], rlast && accepted[1], accepted, native_cycle};
            sent++;
        end
    end

    reg [25:0] packet = 0;
    integer symbols = 0;
    always @(posedge a_clk) begin
        if (invalid) $fatal(1, "Suite sampler discarded an AXI event");
        if (frame) begin
            if (symbols != 0) $fatal(1, "Overlapping frames");
            symbols = 1;
            packet[1:0] = {data1, data0};
        end else if (symbols != 0) begin
            packet[(symbols * 2) +: 2] = {data1, data0};
            symbols++;
            if (symbols == 13) begin
                symbols = 0;
                if (packet[20:16] != 0) begin
                    if (received >= sent || packet[22:0] !== expected[received])
                        $fatal(1, "Native AXI handshakes, last flags or cycle mismatch");
                    received++;
                end
                if (packet[23]) marker_count++;
            end
        end
    end

    initial begin
        repeat (20) @(negedge c_clk);
        resetn = 1;
        repeat (600) @(negedge a_clk);
        @(negedge c_clk) valid = 5'b00101;
        @(negedge c_clk);
        valid = 5'b01000;
        ready[3] = 0;
        @(negedge c_clk) ready[3] = 1;
        @(negedge c_clk);
        valid = 5'b01011;
        wlast = 1;
        @(negedge c_clk);
        valid = 5'b10010;
        wlast = 0;
        rlast = 1;
        @(negedge c_clk) valid = 5'b00010;
        @(negedge c_clk) valid = 0;
        repeat (400) @(negedge a_clk);
        if (sent != 5 || received != sent || marker_count == 0)
            $fatal(1, "Missing suite AXI frames or marker");
        $display("PASS native suite AXI timestamps");
        $finish;
    end
endmodule
