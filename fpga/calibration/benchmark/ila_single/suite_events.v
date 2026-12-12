// Record simultaneous AXI handshakes with one native controller timestamp.
(* keep_hierarchy = "yes" *)
module ramcal_suite_events #(parameter REARM = 0) (
    input c_clk, input c_resetn, input a_clk,
    input arvalid, input arready, input rvalid, input rready, input rlast,
    input awvalid, input awready, input wvalid, input wready, input wlast,
    input bvalid, input bready,
    output reg marker = 0, output reg frame = 0,
    output data0, output data1, output invalid
);
    reg [7:0] marker_timer = 0;
    always @(posedge a_clk) begin
        if (marker_timer == 8'd254) begin
            marker <= !marker;
            marker_timer <= 0;
        end else begin
            marker_timer <= marker_timer + 1'b1;
        end
    end

    (* ASYNC_REG = "TRUE" *) reg [1:0] marker_sync = 0;
    reg marker_last = 0;
    reg [15:0] cycle = 0;
    reg bad = 0;
    reg [3:0] startup = 0;
    wire armed, armed_a;
    wire ready_c;
    reg [2:0] errors = 0;
    wire fifo_reset = !startup[3];
    generate if (REARM) begin : rearm_control
        // Hardware Manager arms only after the host has initialized the buffer.
        ramcal_sampler_control control (
            .clk(c_clk), .probe_out0(armed), .probe_in0({ready_c, errors}));
        xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) arm_cross (
            .src_clk(c_clk), .src_in(armed), .dest_clk(a_clk), .dest_out(armed_a));
    end else begin : continuous_control
        assign armed = 1'b1;
        assign armed_a = 1'b1;
    end endgenerate
    wire ar = c_resetn && arvalid && arready;
    wire r = c_resetn && rvalid && rready;
    wire aw = c_resetn && awvalid && awready;
    wire w = c_resetn && wvalid && wready;
    wire b = c_resetn && bvalid && bready;
    wire mark = marker_sync[1] ^ marker_last;
    wire record = ar || r || aw || w || b || (mark && c_resetn);
    wire full, wr_busy, empty, rd_busy;
    wire write_ready = armed && !fifo_reset && !wr_busy && !full;
    wire [25:0] in_data = {1'b0, marker_sync[1], mark, (w && wlast),
                           (r && rlast), b, w, aw, r, ar, cycle};
    wire [25:0] out_data;
    reg [25:0] frame_data = 0;
    reg [3:0] symbols_left = 0;
    wire read_frame = armed_a && !rd_busy && !empty && symbols_left == 0;
    wire rd_busy_c;
    xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) busy_cross (
        .src_clk(a_clk), .src_in(rd_busy), .dest_clk(c_clk), .dest_out(rd_busy_c));
    assign ready_c = startup[3] && !wr_busy && !rd_busy_c && c_resetn;

    always @(posedge c_clk) begin
        if (REARM && !armed)
            startup <= 0;
        else if (!startup[3] && c_resetn && (marker_sync[1] || startup != 0))
            startup <= startup + 1'b1;
        cycle <= cycle + 1'b1;
        marker_sync <= {marker_sync[0], marker};
        marker_last <= marker_sync[1];
        if (REARM) begin
            if (!armed) begin
                bad <= 0;
                errors <= 0;
            end else begin
                // Bit 0: traffic before FIFO readiness. Bit 1: overflow.
                // Bit 2: controller reset after startup. All remain sticky until disarm.
                if ((!startup[3] || wr_busy) && (ar || r || aw || w || b))
                    errors[0] <= 1;
                if (full && record)
                    errors[1] <= 1;
                if (startup[3] && !c_resetn)
                    errors[2] <= 1;
                bad <= |errors;
            end
        end else if ((!write_ready && (ar || r || aw || w || b)) ||
            (mark && c_resetn && full) || (startup[3] && !c_resetn))
            bad <= 1;
    end

    xpm_fifo_async #(
        .CDC_SYNC_STAGES(2), .FIFO_MEMORY_TYPE("distributed"),
        .FIFO_WRITE_DEPTH(128), .WRITE_DATA_WIDTH(26), .READ_DATA_WIDTH(26),
        .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .USE_ADV_FEATURES("0000"),
        .PROG_EMPTY_THRESH(5), .PROG_FULL_THRESH(117)
    ) events_fifo (
        .rst(fifo_reset), .wr_clk(c_clk), .rd_clk(a_clk),
        .din(in_data), .wr_en(write_ready && record),
        .full(full), .wr_rst_busy(wr_busy), .rd_rst_busy(rd_busy),
        .rd_en(read_frame), .dout(out_data), .empty(empty),
        .injectsbiterr(1'b0), .injectdbiterr(1'b0), .sleep(1'b0)
    );

    always @(posedge a_clk) begin
        frame <= read_frame;
        if (REARM && !armed_a) begin
            frame_data <= 0;
            symbols_left <= 0;
        end else if (read_frame) begin
            frame_data <= out_data;
            symbols_left <= 4'd13;
        end else if (symbols_left != 0) begin
            frame_data <= {2'b0, frame_data[25:2]};
            symbols_left <= symbols_left - 1'b1;
        end
    end
    assign {data1, data0} = frame_data[1:0];

    xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) bad_cross (
        .src_clk(c_clk), .src_in(bad), .dest_clk(a_clk), .dest_out(invalid));
endmodule
