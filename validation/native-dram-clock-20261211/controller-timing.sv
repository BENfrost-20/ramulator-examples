// The archived profiles store time in ninths of a picosecond. Keep that
// integer scale so a deadline on an accelerator edge stays on that edge.
localparam longint unsigned A_PERIOD = 90000;
localparam longint unsigned CLOCK_ORIGIN_FS = 5000000;
localparam longint unsigned C_PERIOD = CONTROLLER_PERIOD;
localparam longint unsigned C_WRITE_DELAY = CONTROLLER_WRITE_GAP * C_PERIOD;
localparam longint unsigned AW_FORWARD =
    A_WRITE_GAP * A_PERIOD + WRITE_FORWARD > C_WRITE_DELAY
    ? A_WRITE_GAP * A_PERIOD + WRITE_FORWARD - C_WRITE_DELAY : 0;

bit controller_edge = 0, controller_seen = 0;
longint unsigned controller_time = 0;
longint unsigned axi_sample_time = 0;
longint unsigned aw_controller_at[0:C_AW-1];

initial begin
  longint unsigned previous_fs = 0;
  longint unsigned next_fs;
  @(posedge clock);
  forever begin
    next_fs = ((controller_time + C_PERIOD) * 1000) / 9;
    #((next_fs - previous_fs) * 1fs);
    previous_fs = next_fs;
    controller_time += C_PERIOD;
    controller_edge <= !controller_edge;
  end
end

// The historical bridge drives AXI inputs before each sampling edge and
// treats deadlines equal to that edge as ready. Keep the same convention.
// The archived accelerator clock is 100 MHz.
always @(negedge clock) begin
  #(5ns - 1fs);
  axi_sample_time = (longint'($realtime / 1fs) + 1 - CLOCK_ORIGIN_FS) * 9 / 1000;
end
