`timescale 1ps/1ps
// Replaces only the official example's AXI traffic generator. The example
// retains its actual DDR4 controller, differential reference clock and DIMM.
module ddr4_kernel_wrapper(input wire memory_clk, memory_resetn, ready,
@@PORTS@@);
  reg kernel_clk=0;
  always #(@@KERNEL_PERIOD_PS@@/2) kernel_clk=~kernel_clk;
  reg [2:0] reset_sync=0;
  always @(posedge kernel_clk or negedge memory_resetn)
    if(!memory_resetn) reset_sync<=0; else reset_sync<={reset_sync[1:0],1'b1};
  wire resetn=reset_sync[2];
  @@SYSTEM@@
  @@ASSIGNS@@
endmodule
