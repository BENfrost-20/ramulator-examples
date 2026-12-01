// Deliver groups of five consecutive controller samples to the kernel-clock ILA.
module ramcal_trace_cdc #(
    parameter WIDTH = 135
) (
    input sample_clk,
    input sample_resetn,
    input [WIDTH-1:0] payload,
    input trigger,
    input debug_clk,
    output reg [5*(WIDTH+1)+1:0] frame,
    output reg frame_trigger
);
    localparam LANE = WIDTH+1;
    localparam BITS = 5*LANE;
    reg [LANE-1:0] sample;
    reg [BITS-1:0] packed_samples;
    reg [4:0] phase;
    reg write_frame;
    reg lost;
    wire full, empty, wr_busy, rd_busy;
    wire [BITS-1:0] read_frame;
    wire lost_debug;
    wire rd_en = !empty && !rd_busy;

    always @(posedge sample_clk) begin
        sample <= {trigger, payload};
        packed_samples <= {sample, packed_samples[BITS-1:LANE]};
        if (!sample_resetn || wr_busy) begin
            phase <= 5'b00001;
            write_frame <= 1'b0;
            lost <= 1'b0;
        end else begin
            phase <= {phase[3:0], phase[4]};
            write_frame <= phase[4];
            if (write_frame && full)
                lost <= 1'b1;
        end
    end

    xpm_fifo_async #(
        .CDC_SYNC_STAGES(2), .FIFO_MEMORY_TYPE("block"),
        .FIFO_WRITE_DEPTH(32), .PROG_EMPTY_THRESH(8), .PROG_FULL_THRESH(24),
        .WRITE_DATA_WIDTH(BITS), .READ_DATA_WIDTH(BITS),
        .READ_MODE("fwft"), .FIFO_READ_LATENCY(0), .USE_ADV_FEATURES("0000")
    ) frames (
        .rst(!sample_resetn),
        .wr_clk(sample_clk), .wr_en(write_frame && sample_resetn && !wr_busy && !full),
        .din(packed_samples), .full(full), .wr_rst_busy(wr_busy),
        .rd_clk(debug_clk), .rd_en(rd_en), .dout(read_frame),
        .empty(empty), .rd_rst_busy(rd_busy),
        .injectsbiterr(1'b0), .injectdbiterr(1'b0), .sleep(1'b0)
    );

    xpm_cdc_single #(.DEST_SYNC_FF(2), .SRC_INPUT_REG(0)) loss_flag (
        .src_clk(1'b0), .src_in(lost), .dest_clk(debug_clk), .dest_out(lost_debug)
    );

    always @(posedge debug_clk) begin
        frame <= {lost_debug, rd_en, read_frame};
        frame_trigger <= rd_en && (read_frame[LANE-1] || read_frame[2*LANE-1]
                                  || read_frame[3*LANE-1] || read_frame[4*LANE-1]
                                  || read_frame[5*LANE-1]);
    end
endmodule
