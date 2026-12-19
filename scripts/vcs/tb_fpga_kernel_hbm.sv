`timescale 1ps/1ps
module tb_fpga_kernel_hbm;
  reg kernel_clk=0, memory_clk=0, ref_clk=0, resetn=0;
  wire ready;
  always #(@@KERNEL_PERIOD_PS@@/2) kernel_clk=~kernel_clk;
  always #(@@MEMORY_PERIOD_PS@@/2) memory_clk=~memory_clk;
  always #(@@REF_PERIOD_PS@@/2) ref_clk=~ref_clk;
  initial begin repeat(470) @(negedge kernel_clk); resetn=1; end
  @@SYSTEM@@
  wire [@@DATA_BYTES@@-1:0] write_parity;
  genvar lane;
  generate for(lane=0;lane<@@DATA_BYTES@@;lane++) begin: parity
    assign write_parity[lane]=^m.wdata[lane*8+:8];
  end endgenerate
  @@IP_INSTANCE@@
endmodule
