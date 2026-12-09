// Timestamp accepted reads in the HBM domain. Serialize only after crossing to A.
(* keep_hierarchy = "yes" *)
module ramcal_timestamp_events (
    input c_clk, input c_resetn, input a_clk,
    input arvalid, input arready, input rvalid, input rready, input rlast,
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
    reg pending = 0;
    reg bad = 0;
    // Apply a write-clock-synchronous reset before enabling the async FIFO.
    reg [3:0] startup = 0;
    wire fifo_reset = !startup[3];
    wire ar = c_resetn && arvalid && arready;
    wire r = c_resetn && rvalid && rready;
    wire mark = marker_sync[1] ^ marker_last;
    wire full, wr_busy, empty, rd_busy;
    wire write_ready = !fifo_reset && !wr_busy && !full;
    wire [19:0] in_data = {marker_sync[1], mark, r, ar, cycle};
    wire [19:0] out_data;
    reg [19:0] frame_data = 0;
    reg [3:0] symbols_left = 0;
    wire read_frame = !rd_busy && !empty && symbols_left == 0;

    always @(posedge c_clk) begin
        if (!startup[3] && c_resetn && (marker_sync[1] || startup != 0))
            startup <= startup + 1'b1;
        cycle <= cycle + 1'b1;
        marker_sync <= {marker_sync[0], marker};
        marker_last <= marker_sync[1];
        if (ar) pending <= 1;
        if (r || !c_resetn) pending <= 0;
        if ((ar && (pending || r)) || (r && !pending) ||
            (c_resetn && rvalid && (!rready || !rlast)) ||
            (!c_resetn && pending) || (!write_ready && (ar || r || (mark && !fifo_reset && !wr_busy))))
            bad <= 1;
    end

    xpm_fifo_async #(
        .CDC_SYNC_STAGES(2), .FIFO_MEMORY_TYPE("distributed"),
        .FIFO_WRITE_DEPTH(16), .WRITE_DATA_WIDTH(20), .READ_DATA_WIDTH(20),
        .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .USE_ADV_FEATURES("0000"),
        .PROG_EMPTY_THRESH(5), .PROG_FULL_THRESH(11)
    ) events_fifo (
        .rst(fifo_reset), .wr_clk(c_clk), .rd_clk(a_clk),
        .din(in_data), .wr_en(write_ready && (ar || r || mark)),
        .full(full), .wr_rst_busy(wr_busy),
        .rd_en(read_frame), .dout(out_data), .empty(empty), .rd_rst_busy(rd_busy),
        .injectsbiterr(1'b0), .injectdbiterr(1'b0), .sleep(1'b0)
    );

    always @(posedge a_clk) begin
        frame <= read_frame;
        if (read_frame) begin
            frame_data <= out_data;
            symbols_left <= 4'd10;
        end else if (symbols_left != 0) begin
            frame_data <= {2'b0, frame_data[19:2]};
            symbols_left <= symbols_left - 1'b1;
        end
    end
    assign {data1, data0} = frame_data[1:0];

    xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) bad_cross (
        .src_clk(c_clk), .src_in(bad), .dest_clk(a_clk), .dest_out(invalid));
endmodule
