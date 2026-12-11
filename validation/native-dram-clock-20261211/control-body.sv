  integer cycle_count=0, reads=0, writes=0, remaining_w_gap=0;
  bit have_aw=0;
  assign m_axi_0_wready = memory_wready && write_allowed;
  wire write_allowed = A_W_GAP == 0 || (have_aw && remaining_w_gap <= 1);

  always @(posedge ap_clk) begin
    cycle_count <= cycle_count + 1;
    if (ap_rst_n) begin
      if (remaining_w_gap > 0) remaining_w_gap <= remaining_w_gap - 1;
      if (m_axi_0_awvalid && m_axi_0_awready) begin
        have_aw <= 1;
        remaining_w_gap <= A_W_GAP;
        $display("EV AW %0d %h",cycle_count,m_axi_0_awaddr);
      end
      if (m_axi_0_wvalid && m_axi_0_wready) begin
        have_aw <= 0;
        $display("EV W %0d %h",cycle_count,m_axi_0_wstrb);
      end
      if (m_axi_0_bvalid && m_axi_0_bready) begin
        writes <= writes + 1;
        $display("EV B %0d",cycle_count);
      end
      if (m_axi_0_arvalid && m_axi_0_arready) $display("EV AR %0d %h",cycle_count,m_axi_0_araddr);
      if (m_axi_0_rvalid && m_axi_0_rready && m_axi_0_rlast) begin
        reads <= reads + 1;
        $display("EV R %0d",cycle_count);
      end
    end
  end

  // The caller enters on a falling edge. Start immediately, as the archived
  // benchmark does, and return on the falling edge after the response.
  task automatic write_reg(input logic [7:0] addr, input logic [31:0] value);
    bit a_done=0, w_done=0;
    if (!MATCH_ARCHIVED_CONTROL) @(negedge ap_clk);
    s_axi_control_awaddr=addr; s_axi_control_awvalid=1;
    s_axi_control_wdata=value; s_axi_control_wstrb=15; s_axi_control_wvalid=1;
    s_axi_control_bready=0;
    while (!a_done || !w_done) begin
      @(posedge ap_clk);
      a_done |= s_axi_control_awvalid && s_axi_control_awready;
      w_done |= s_axi_control_wvalid && s_axi_control_wready;
      @(negedge ap_clk);
      s_axi_control_awvalid=!a_done; s_axi_control_wvalid=!w_done;
    end
    s_axi_control_bready=1;
    do @(posedge ap_clk); while(!s_axi_control_bvalid);
    if (s_axi_control_bresp != 0) $fatal(1,"AXI-Lite write response");
    @(negedge ap_clk); s_axi_control_bready=0;
  endtask

  task automatic read_reg(input logic [7:0] addr, output logic [31:0] value);
    if (!MATCH_ARCHIVED_CONTROL) @(negedge ap_clk);
    s_axi_control_araddr=addr;
    s_axi_control_arvalid=1; s_axi_control_rready=0;
    do @(posedge ap_clk); while (!s_axi_control_arready);
    @(negedge ap_clk); s_axi_control_arvalid=0; s_axi_control_rready=1;
    do @(posedge ap_clk); while (!s_axi_control_rvalid);
    if (s_axi_control_rresp != 0) $fatal(1,"AXI-Lite read response");
    value=s_axi_control_rdata;
    @(negedge ap_clk); s_axi_control_rready=0;
  endtask

  logic [31:0] words, operations, stride, seed, mode, wanted, rr, wr;
  logic [31:0] reg_value, core_lo, core_hi, drain_lo, drain_hi;
  initial begin
    if ((m_next(1) & 255) != 2) $fatal(1,"MDPI setup");
    if (!$value$plusargs("words=%d",words) || !$value$plusargs("operations=%d",operations) ||
        !$value$plusargs("stride=%d",stride) || !$value$plusargs("seed=%d",seed) ||
        !$value$plusargs("mode=%d",mode) || !$value$plusargs("base=%d",physical_base) ||
        !$value$plusargs("bank_base=%d",bank_base) || !$value$plusargs("checksum=%d",wanted) ||
        !$value$plusargs("reads=%d",rr) || !$value$plusargs("writes=%d",wr))
      $fatal(1,"Missing case configuration");
    repeat(8) @(negedge ap_clk);
    ap_rst_n=1;
    read_reg(88,reg_value);
    if (reg_value != 32'h4d424e31) $fatal(1,"Benchmark ABI");
    write_reg(32,physical_base[31:0]); write_reg(36,physical_base[63:32]);
    write_reg(64,words); write_reg(68,operations); write_reg(72,stride);
    write_reg(76,seed); write_reg(80,mode);
    write_reg(0,1);
    do read_reg(0,reg_value); while (!(reg_value & 4));
    if (reg_value & 9) $fatal(1,"AXI error or busy");
    read_reg(4,reg_value);
    if (reg_value != 1) $fatal(1,"Generation");
    read_reg(128,core_lo); read_reg(132,core_hi);
    read_reg(136,drain_lo); read_reg(140,drain_hi);
    read_reg(84,reg_value);
    if (reg_value != wanted || reads != rr || writes != wr || {core_hi,core_lo} == 0 ||
        {drain_hi,drain_lo} < {core_hi,core_lo})
      $fatal(1,"Counter/checksum mismatch %0d %0d %0d",reg_value,reads,writes);
    $display("RESULT %0d %0d %0d %0d %0d %0d", {core_hi,core_lo}, {drain_hi,drain_lo},
             reg_value, reads,writes, memory.memory_period_ps);
    $finish;
  end
  initial begin #200000; $fatal(1,"Replay watchdog"); end
endmodule
