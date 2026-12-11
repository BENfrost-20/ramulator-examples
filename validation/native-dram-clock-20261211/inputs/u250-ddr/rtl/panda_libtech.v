// 
// Politecnico di Milano
// Code created using PandA - Version: PandA 2026.11 - Revision 622610fd517e38cd1fb7a47f1dfc3314314a1778-HEAD - Date 2026-11-30T01:01:38
// Bambu executed with: '/data2/home/pelorosso/thesis/PandA-bambu-ferrandi/install/bin/bambu' '--device-name=xcu250-2Lfigd2104' '--clock-period=10.0' '--compiler=I386_CLANG13' '-m64' '-O2' '--top-fname=memory_benchmark' '--generate-interface=INFER' '--memory-allocation-policy=NO_BRAM' '--channels-type=MEM_ACC_11' '--channels-number=1' '--base-address=1073741824' '--output-directory=/data2/home/pelorosso/u55c-hacc-ila.gBHhMs1s/src/.fpga/ramcal-night.WfCpydb6/src/.fpga/hacc-memory-benchmark-u250-ddr.ldaUoJ6w/generated/memory_benchmark/hls' '/data2/home/pelorosso/u55c-hacc-ila.gBHhMs1s/src/.fpga/ramcal-night.WfCpydb6/src/.fpga/hacc-memory-benchmark-u250-ddr.ldaUoJ6w/generated/memory_benchmark/snapshot/inputs/fpga/calibration/benchmark/memory_benchmark.c'
// 
// Send any bug to: panda-info@polimi.it
// ************************************************************************
// The following text holds for all the components tagged with MIT.
// They are all part of the PandA/Bambu IP LIBRARY.
// Copyright (C) 2004-2026 Politecnico di Milano
// 
// Permission is hereby granted, free of charge, to any person obtaining a copy
// of this software and associated documentation files (the \"Software\"), to deal
// in the Software without restriction, including without limitation the rights
// to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
// copies of the Software, and to permit persons to whom the Software is
// furnished to do so, subject to the following conditions:
// 
// The above copyright notice and this permission notice shall be included in all
// copies or substantial portions of the Software.
// 
// THE SOFTWARE IS PROVIDED \"AS IS\", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
// IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
// FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
// AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
// LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
// OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
// SOFTWARE.
// ************************************************************************


`ifndef _SIM_HAVE_CLOG2
`ifdef __ICARUS__
  `define _SIM_HAVE_CLOG2
`endif
`ifdef VERILATOR
  `define _SIM_HAVE_CLOG2
`endif
`ifdef MODEL_TECH
  `define _SIM_HAVE_CLOG2
`endif
`ifdef VCS
  `define _SIM_HAVE_CLOG2
`endif
`ifdef NCVERILOG
  `define _SIM_HAVE_CLOG2
`endif
`ifdef XILINX_SIMULATOR
  `define _SIM_HAVE_CLOG2
`endif
`ifdef XILINX_ISIM
  `define _SIM_HAVE_CLOG2
`endif
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _register_SE_DEFINED
`define _register_SE_DEFINED
`timescale 1ns / 1ps
module register_SE(clock,
  reset,
  in1,
  wenable,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_out1=1;
  // IN
  input clock;
  input reset;
  input [BITSIZE_in1-1:0] in1;
  input wenable;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  
  reg [BITSIZE_out1-1:0] reg_out1 =0;
  assign out1 = reg_out1;
  always @(posedge clock)
    if (wenable)
      reg_out1 <= in1;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _multi_read_cond_FU_DEFINED
`define _multi_read_cond_FU_DEFINED
`timescale 1ns / 1ps
module multi_read_cond_FU(in1,
  out1);
  parameter BITSIZE_in1=1, PORTSIZE_in1=1,
    BITSIZE_out1=1;
  // IN
  input [(PORTSIZE_in1*BITSIZE_in1)+(-1):0] in1;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _UUdata_converter_FU_DEFINED
`define _UUdata_converter_FU_DEFINED
`timescale 1ns / 1ps
module UUdata_converter_FU(in1,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  generate
  if (BITSIZE_out1 <= BITSIZE_in1)
  begin
    assign out1 = in1[BITSIZE_out1-1:0];
  end
  else
  begin
    assign out1 = {{(BITSIZE_out1-BITSIZE_in1){1'b0}},in1};
  end
  endgenerate
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_bitcast_node_FU_DEFINED
`define _ui_bitcast_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_bitcast_node_FU(in1,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _MEMORY_CTRL_DEFINED
`define _MEMORY_CTRL_DEFINED
`timescale 1ns / 1ps
module MEMORY_CTRL(clock,
  start_port,
  reset,
  in1,
  in2,
  in3,
  in4,
  sel_LOAD,
  sel_STORE,
  done_port,
  out1,
  Min_oe_ram,
  Mout_oe_ram,
  Min_we_ram,
  Mout_we_ram,
  Min_addr_ram,
  Mout_addr_ram,
  M_Rdata_ram,
  Min_Wdata_ram,
  Mout_Wdata_ram,
  Min_data_ram_size,
  Mout_data_ram_size,
  M_DataRdy,
  Mout_back_pressure);
  parameter USE_BACK_PRESSURE=0,
    BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_in3=1,
    BITSIZE_out1=1,
    BITSIZE_Min_addr_ram=1,
    BITSIZE_Mout_addr_ram=1,
    BITSIZE_M_Rdata_ram=8,
    BITSIZE_Min_Wdata_ram=8,
    BITSIZE_Mout_Wdata_ram=8,
    BITSIZE_Min_data_ram_size=1,
    BITSIZE_Mout_data_ram_size=1;
  // IN
  input clock;
  input start_port;
  input reset;
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  input [BITSIZE_in3-1:0] in3;
  input in4;
  input sel_LOAD;
  input sel_STORE;
  input Min_oe_ram;
  input Min_we_ram;
  input [BITSIZE_Min_addr_ram-1:0] Min_addr_ram;
  input [BITSIZE_M_Rdata_ram-1:0] M_Rdata_ram;
  input [BITSIZE_Min_Wdata_ram-1:0] Min_Wdata_ram;
  input [BITSIZE_Min_data_ram_size-1:0] Min_data_ram_size;
  input M_DataRdy;
  input Mout_back_pressure;
  // OUT
  output done_port;
  output [BITSIZE_out1-1:0] out1;
  output Mout_oe_ram;
  output Mout_we_ram;
  output [BITSIZE_Mout_addr_ram-1:0] Mout_addr_ram;
  output [BITSIZE_Mout_Wdata_ram-1:0] Mout_Wdata_ram;
  output [BITSIZE_Mout_data_ram_size-1:0] Mout_data_ram_size;
  
  wire [BITSIZE_in2-1:0] tmp_addr;
  wire int_sel_LOAD;
  wire int_sel_STORE;
  
  generate 
    if(USE_BACK_PRESSURE == 1)
    begin
      reg int_sel_LOAD_old;
      reg int_sel_STORE_old;
      wire int_sel_LOAD_old_next;
      wire int_sel_STORE_old_next;
  
      assign int_sel_LOAD_old_next = Mout_back_pressure && (sel_LOAD || int_sel_LOAD_old);
      assign int_sel_STORE_old_next = Mout_back_pressure && (sel_STORE || int_sel_STORE_old);
      always @(posedge clock)
      if(reset == 1'b0)
      begin
        int_sel_LOAD_old <= 0;
        int_sel_STORE_old <= 0;
      end
      else
      begin
        int_sel_LOAD_old <= int_sel_LOAD_old_next;
        int_sel_STORE_old <= int_sel_STORE_old_next;
      end
      assign int_sel_LOAD = (in4 && sel_LOAD) || int_sel_LOAD_old;
      assign int_sel_STORE = (in4 && sel_STORE) || int_sel_STORE_old;
    end
    else
    begin
      assign int_sel_LOAD = in4 && sel_LOAD;
      assign int_sel_STORE = in4 && sel_STORE;
    end
  endgenerate
  
  assign tmp_addr = in2;
  assign Mout_addr_ram = (int_sel_LOAD || int_sel_STORE) ? tmp_addr : Min_addr_ram;
  assign Mout_oe_ram = int_sel_LOAD ? 1'b1 : Min_oe_ram;
  assign Mout_we_ram = int_sel_STORE ? 1'b1 : Min_we_ram;
  assign out1 = M_Rdata_ram[BITSIZE_out1-1:0];
  assign Mout_Wdata_ram = int_sel_STORE ? in1 : Min_Wdata_ram;
  assign Mout_data_ram_size = int_sel_STORE || int_sel_LOAD ? in3[BITSIZE_in3-1:0] : Min_data_ram_size;
  assign done_port = (M_DataRdy && in4) || (!in4 && (sel_STORE || sel_LOAD));
  // Add assertion here
  // psl default clock = (posedge clock);
  // psl ERROR_Min_we_ram_Min_oe_ram: assert never {Min_we_ram && Min_oe_ram};
  // psl ERROR_LOAD_Min_oe_ram: assert never {int_sel_LOAD && Min_oe_ram};
  // psl ERROR_STORE_Min_we_ram: assert never {int_sel_STORE && Min_we_ram};
  // psl ERROR_STORE_LOAD: assert never {int_sel_STORE && int_sel_LOAD};
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_add_node_FU_DEFINED
`define _ui_add_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_add_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 + in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_and_node_FU_DEFINED
`define _ui_and_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_and_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 & in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2016-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_concat_bit_node_FU_DEFINED
`define _ui_concat_bit_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_concat_bit_node_FU(in1,
  in2,
  in3,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_in3=1,
    BITSIZE_out1=1,
    OFFSET_PARAMETER=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  input [BITSIZE_in3-1:0] in3;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  localparam nbit_out = BITSIZE_out1 > OFFSET_PARAMETER ? BITSIZE_out1 : 1+OFFSET_PARAMETER;
  wire [nbit_out-1:0] tmp_in1;
  wire [OFFSET_PARAMETER-1:0] tmp_in2;
  generate
    if(BITSIZE_in1 >= nbit_out)
      assign tmp_in1=in1[nbit_out-1:0];
    else
      assign tmp_in1={{(nbit_out-BITSIZE_in1){1'b0}},in1};
  endgenerate
  generate
    if(BITSIZE_in2 >= OFFSET_PARAMETER)
      assign tmp_in2=in2[OFFSET_PARAMETER-1:0];
    else
      assign tmp_in2={{(OFFSET_PARAMETER-BITSIZE_in2){1'b0}},in2};
  endgenerate
  assign out1 = {tmp_in1[nbit_out-1:OFFSET_PARAMETER] , tmp_in2};
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_eq_node_FU_DEFINED
`define _ui_eq_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_eq_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 == in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_ge_node_FU_DEFINED
`define _ui_ge_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_ge_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 >= in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_gep_node_FU_DEFINED
`define _ui_gep_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_gep_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1,
    LSB_PARAMETER=-1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  wire [BITSIZE_out1-1:0] in1_tmp;
  wire [BITSIZE_out1-1:0] in2_tmp;
  assign in1_tmp = in1;
  assign in2_tmp = in2;generate if (BITSIZE_out1 > LSB_PARAMETER) assign out1[BITSIZE_out1-1:LSB_PARAMETER] = (in1_tmp[BITSIZE_out1-1:LSB_PARAMETER] + in2_tmp[BITSIZE_out1-1:LSB_PARAMETER]); else assign out1 = 0; endgenerate
  generate if (LSB_PARAMETER != 0 && BITSIZE_out1 > LSB_PARAMETER) assign out1[LSB_PARAMETER-1:0] = 0; endgenerate
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_gt_node_FU_DEFINED
`define _ui_gt_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_gt_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 > in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_le_node_FU_DEFINED
`define _ui_le_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_le_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 <= in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_lt_node_FU_DEFINED
`define _ui_lt_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_lt_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 < in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_or_node_FU_DEFINED
`define _ui_or_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_or_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 | in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_select_node_FU_DEFINED
`define _ui_select_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_select_node_FU(in1,
  in2,
  in3,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_in3=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  input [BITSIZE_in3-1:0] in3;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 != 0 ? in2 : in3;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_shl_node_FU_DEFINED
`define _ui_shl_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_shl_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1,
    PRECISION=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  `ifndef _SIM_HAVE_CLOG2
    function integer log2;
       input integer value;
       integer temp_value;
      begin
        temp_value = value-1;
        for (log2=0; temp_value>0; log2=log2+1)
          temp_value = temp_value>>1;
      end
    endfunction
  `endif
  `ifdef _SIM_HAVE_CLOG2
    localparam arg2_bitsize = $clog2(PRECISION);
  `else
    localparam arg2_bitsize = log2(PRECISION);
  `endif
  generate
    if(BITSIZE_in2 > arg2_bitsize)
      assign out1 = in1 << in2[arg2_bitsize-1:0];
    else
      assign out1 = in1 << in2;
  endgenerate
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_shr_node_FU_DEFINED
`define _ui_shr_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_shr_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1,
    PRECISION=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  `ifndef _SIM_HAVE_CLOG2
    function integer log2;
       input integer value;
       integer temp_value;
      begin
        temp_value = value-1;
        for (log2=0; temp_value>0; log2=log2+1)
          temp_value = temp_value>>1;
      end
    endfunction
  `endif
  `ifdef _SIM_HAVE_CLOG2
    localparam arg2_bitsize = $clog2(PRECISION);
  `else
    localparam arg2_bitsize = log2(PRECISION);
  `endif
  generate
    if(BITSIZE_in2 > arg2_bitsize)
      assign out1 = in1 >> (in2[arg2_bitsize-1:0]);
    else
      assign out1 = in1 >> in2;
  endgenerate

endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_sub_node_FU_DEFINED
`define _ui_sub_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_sub_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 - in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_ternary_add_node_FU_DEFINED
`define _ui_ternary_add_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_ternary_add_node_FU(in1,
  in2,
  in3,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_in3=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  input [BITSIZE_in3-1:0] in3;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 + in2 + in3;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _ui_xor_node_FU_DEFINED
`define _ui_xor_node_FU_DEFINED
`timescale 1ns / 1ps
module ui_xor_node_FU(in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  assign out1 = in1 ^ in2;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2024-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _MUX2_GATE_DEFINED
`define _MUX2_GATE_DEFINED
`timescale 1ns / 1ps
module MUX2_GATE(sel,
  in1,
  in2,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_in2=1,
    BITSIZE_out1=1;
  // IN
  input sel;
  input [BITSIZE_in1-1:0] in1;
  input [BITSIZE_in2-1:0] in2;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  
  reg [BITSIZE_out1-1:0] out1;
  always @(*)
  begin
    if (sel == 1'b0)
    begin
      out1 = in2;
    end
    else
    begin
      out1 = in1;
    end
  end

endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2004-2026 Politecnico di Milano
// Author(s): Fabrizio Ferrandi <fabrizio.ferrandi@polimi.it>
// License: MIT
`ifndef _register_AR_DEFINED
`define _register_AR_DEFINED
`timescale 1ns / 1ps
module register_AR(clock,
  reset,
  in1,
  out1);
  parameter BITSIZE_in1=1,
    BITSIZE_out1=1;
  // IN
  input clock;
  input reset;
  input [BITSIZE_in1-1:0] in1;
  // OUT
  output [BITSIZE_out1-1:0] out1;
  
  reg [BITSIZE_out1-1:0] reg_out1 =0;
  assign out1 = reg_out1;
  always @(posedge clock or negedge reset)
    if (reset == 1'b0)
      reg_out1 <= {BITSIZE_out1{1'b0}};
    else
      reg_out1 <= in1;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2020-2025 Politecnico di Milano
// Author(s): Giovanni Gozzi <giovanni.gozzi@polimi.it>
// License: MIT
`ifndef _bus_request_filter_DEFINED
`define _bus_request_filter_DEFINED
`timescale 1ns / 1ps
module bus_request_filter(Mout_oe_ram_in,
  Mout_we_ram_in,
  Mout_addr_ram_in,
  Mout_oe_ram,
  Mout_we_ram,
  Mout_addr_ram,
  S_oe_ram,
  S_we_ram,
  S_addr_ram);
  parameter EXTERNAL_ADDR=0,
    BITSIZE_Mout_addr_ram_in=1,
    BITSIZE_Mout_addr_ram=1,
    BITSIZE_S_addr_ram=1;
  // IN
  input Mout_oe_ram_in;
  input Mout_we_ram_in;
  input [BITSIZE_Mout_addr_ram_in-1:0] Mout_addr_ram_in;
  // OUT
  output Mout_oe_ram;
  output Mout_we_ram;
  output [BITSIZE_Mout_addr_ram-1:0] Mout_addr_ram;
  output S_oe_ram;
  output S_we_ram;
  output [BITSIZE_S_addr_ram-1:0] S_addr_ram;
  
  assign Mout_oe_ram = Mout_addr_ram_in < EXTERNAL_ADDR ? 0 : Mout_oe_ram_in;
  assign Mout_we_ram = Mout_addr_ram_in < EXTERNAL_ADDR ? 0 : Mout_we_ram_in;
  assign Mout_addr_ram = Mout_addr_ram_in;
  assign S_oe_ram = Mout_addr_ram_in < EXTERNAL_ADDR ? Mout_oe_ram_in : 0;
  assign S_we_ram = Mout_addr_ram_in < EXTERNAL_ADDR ? Mout_we_ram_in : 0;
  assign S_addr_ram = Mout_addr_ram_in;
endmodule
`endif

// This component is part of the PANDA/BAMBU IP LIBRARY
// Copyright (C) 2023-2026 Politecnico di Milano
// Author(s): Giovanni Gozzi <giovanni.gozzi@polimi.it>
// License: MIT
`ifndef _MinimalAXI4Adapter_DEFINED
`define _MinimalAXI4Adapter_DEFINED
`timescale 1ns / 1ps
module MinimalAXI4Adapter(clock,
  reset,
  Mout_oe_ram,
  Mout_we_ram,
  Mout_addr_ram,
  Mout_Wdata_ram,
  Mout_data_ram_size,
  Mout_tag,
  Mout_back_pressure,
  M_DataRdy,
  M_Rdata_ram,
  M_back_pressure,
  M_tag,
  m_axi_arid,
  m_axi_araddr,
  m_axi_arlen,
  m_axi_arsize,
  m_axi_arburst,
  m_axi_arlock,
  m_axi_arcache,
  m_axi_arprot,
  m_axi_arqos,
  m_axi_arregion,
  m_axi_aruser,
  m_axi_arvalid,
  m_axi_arready,
  m_axi_rid,
  m_axi_rdata,
  m_axi_rresp,
  m_axi_rlast,
  m_axi_rvalid,
  m_axi_rready,
  m_axi_awid,
  m_axi_awaddr,
  m_axi_awlen,
  m_axi_awsize,
  m_axi_awburst,
  m_axi_awlock,
  m_axi_awcache,
  m_axi_awprot,
  m_axi_awqos,
  m_axi_awregion,
  m_axi_awuser,
  m_axi_awvalid,
  m_axi_awready,
  m_axi_wdata,
  m_axi_wstrb,
  m_axi_wlast,
  m_axi_wvalid,
  m_axi_wready,
  m_axi_wuser,
  m_axi_bid,
  m_axi_bresp,
  m_axi_bvalid,
  m_axi_bready);
  parameter BURST_TYPE=0,
    BITSIZE_Mout_addr_ram=1,
    BITSIZE_Mout_Wdata_ram=1,
    BITSIZE_Mout_data_ram_size=1,
    BITSIZE_Mout_tag=1,
    BITSIZE_M_Rdata_ram=1,
    BITSIZE_M_tag=1,
    BITSIZE_m_axi_arid=1,
    BITSIZE_m_axi_araddr=1,
    BITSIZE_m_axi_arlen=1,
    BITSIZE_m_axi_arsize=3,
    BITSIZE_m_axi_arburst=2,
    BITSIZE_m_axi_arcache=4,
    BITSIZE_m_axi_arprot=3,
    BITSIZE_m_axi_arqos=4,
    BITSIZE_m_axi_arregion=4,
    BITSIZE_m_axi_aruser=1,
    BITSIZE_m_axi_rid=1,
    BITSIZE_m_axi_rdata=1,
    BITSIZE_m_axi_rresp=2,
    BITSIZE_m_axi_awid=1,
    BITSIZE_m_axi_awaddr=1,
    BITSIZE_m_axi_awlen=1,
    BITSIZE_m_axi_awsize=3,
    BITSIZE_m_axi_awburst=2,
    BITSIZE_m_axi_awcache=4,
    BITSIZE_m_axi_awprot=3,
    BITSIZE_m_axi_awqos=4,
    BITSIZE_m_axi_awregion=4,
    BITSIZE_m_axi_awuser=1,
    BITSIZE_m_axi_wdata=1,
    BITSIZE_m_axi_wstrb=1,
    BITSIZE_m_axi_wuser=1,
    BITSIZE_m_axi_bid=1,
    BITSIZE_m_axi_bresp=2;
  // IN
  input clock;
  input reset;
  input Mout_oe_ram;
  input Mout_we_ram;
  input [BITSIZE_Mout_addr_ram-1:0] Mout_addr_ram;
  input [BITSIZE_Mout_Wdata_ram-1:0] Mout_Wdata_ram;
  input [BITSIZE_Mout_data_ram_size-1:0] Mout_data_ram_size;
  input [BITSIZE_Mout_tag-1:0] Mout_tag;
  input M_back_pressure;
  input m_axi_arready;
  input [BITSIZE_m_axi_rid-1:0] m_axi_rid;
  input [BITSIZE_m_axi_rdata-1:0] m_axi_rdata;
  input [BITSIZE_m_axi_rresp-1:0] m_axi_rresp;
  input m_axi_rlast;
  input m_axi_rvalid;
  input m_axi_awready;
  input m_axi_wready;
  input [BITSIZE_m_axi_bid-1:0] m_axi_bid;
  input [BITSIZE_m_axi_bresp-1:0] m_axi_bresp;
  input m_axi_bvalid;
  // OUT
  output Mout_back_pressure;
  output M_DataRdy;
  output [BITSIZE_M_Rdata_ram-1:0] M_Rdata_ram;
  output [BITSIZE_M_tag-1:0] M_tag;
  output [BITSIZE_m_axi_arid-1:0] m_axi_arid;
  output [BITSIZE_m_axi_araddr-1:0] m_axi_araddr;
  output [BITSIZE_m_axi_arlen-1:0] m_axi_arlen;
  output [BITSIZE_m_axi_arsize-1:0] m_axi_arsize;
  output [BITSIZE_m_axi_arburst-1:0] m_axi_arburst;
  output m_axi_arlock;
  output [BITSIZE_m_axi_arcache-1:0] m_axi_arcache;
  output [BITSIZE_m_axi_arprot-1:0] m_axi_arprot;
  output [BITSIZE_m_axi_arqos-1:0] m_axi_arqos;
  output [BITSIZE_m_axi_arregion-1:0] m_axi_arregion;
  output [BITSIZE_m_axi_aruser-1:0] m_axi_aruser;
  output m_axi_arvalid;
  output m_axi_rready;
  output [BITSIZE_m_axi_awid-1:0] m_axi_awid;
  output [BITSIZE_m_axi_awaddr-1:0] m_axi_awaddr;
  output [BITSIZE_m_axi_awlen-1:0] m_axi_awlen;
  output [BITSIZE_m_axi_awsize-1:0] m_axi_awsize;
  output [BITSIZE_m_axi_awburst-1:0] m_axi_awburst;
  output m_axi_awlock;
  output [BITSIZE_m_axi_awcache-1:0] m_axi_awcache;
  output [BITSIZE_m_axi_awprot-1:0] m_axi_awprot;
  output [BITSIZE_m_axi_awqos-1:0] m_axi_awqos;
  output [BITSIZE_m_axi_awregion-1:0] m_axi_awregion;
  output [BITSIZE_m_axi_awuser-1:0] m_axi_awuser;
  output m_axi_awvalid;
  output [BITSIZE_m_axi_wdata-1:0] m_axi_wdata;
  output [BITSIZE_m_axi_wstrb-1:0] m_axi_wstrb;
  output m_axi_wlast;
  output m_axi_wvalid;
  output [BITSIZE_m_axi_wuser-1:0] m_axi_wuser;
  output m_axi_bready;
  
  assign m_axi_arlen = 0;
  assign m_axi_arburst = BURST_TYPE;
  assign m_axi_arlock = 0;
  assign m_axi_arcache = 0;
  assign m_axi_arprot = 0;
  assign m_axi_arqos = 0;
  assign m_axi_awlen = 0;
  assign m_axi_awburst = BURST_TYPE;
  assign m_axi_awlock = 0;
  assign m_axi_awcache = 0;
  assign m_axi_awprot = 0;
  assign m_axi_awqos = 0;
  assign m_axi_wlast = 1;
  
  `ifndef _SIM_HAVE_CLOG2
  function integer log2;
    input integer value;
    integer temp_value, j;
    begin
      temp_value = value - 1;
      log2 = 0;
      for(j = 0; j < 32; j = j + 1) begin
        if(temp_value > 0) begin
          temp_value = temp_value >> 1;
          log2 = log2 + 1;
        end
      end
    end
  endfunction
  `endif
  
  localparam BYTES_PER_WORD = BITSIZE_m_axi_rdata / 8;
  `ifdef _SIM_HAVE_CLOG2
  localparam BYTE_OFFSET_BITS = BYTES_PER_WORD > 1 ? $clog2(BYTES_PER_WORD) : 1;
  `else
  localparam BYTE_OFFSET_BITS = BYTES_PER_WORD > 1 ? log2(BYTES_PER_WORD) : 1;
  `endif
  
  wire [2 : 0] size_next;
  
  wire [2:0] transfer_bytes = Mout_data_ram_size[5:3];
  assign size_next = (transfer_bytes > 3'd4) ? 3'd3 :
                     (transfer_bytes > 3'd2) ? 3'd2 :
                     (transfer_bytes > 3'd1) ? 3'd1 : 3'd0;
  
  reg Mout_back_pressure_reg;
  reg double_answer_first;
  wire double_answer_first_next;
  reg double_answer_second;
  wire double_answer_second_next;
  
  reg m_axi_awvalid_reg, m_axi_awvalid_next;
  reg m_axi_wvalid_reg, m_axi_wvalid_next;
  reg m_axi_arvalid_reg, m_axi_arvalid_next;
  
  always @(*)
  begin
    Mout_back_pressure_reg = 0;
    if(m_axi_awvalid_reg && !m_axi_awready)
    begin
      Mout_back_pressure_reg = 1;
    end
    else if(m_axi_wvalid_reg && !m_axi_wready)
    begin
      Mout_back_pressure_reg = 1;
    end
    else if(m_axi_arvalid_reg && !m_axi_arready)
    begin
      Mout_back_pressure_reg = 1;
    end
  end
  
  assign Mout_back_pressure = Mout_back_pressure_reg;
  
  reg M_back_pressure_old;
  reg [BITSIZE_M_tag - 1 : 0] m_axi_bid_reg;
  wire [BITSIZE_M_tag - 1 : 0] m_axi_bid_reg_next;
  reg [BITSIZE_M_tag - 1 : 0] m_axi_rid_reg;
  wire [BITSIZE_M_tag - 1 : 0] m_axi_rid_reg_next;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      M_back_pressure_old <= 0;
    end
    else
    begin
      M_back_pressure_old <= M_back_pressure;
    end
  end
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_bid_reg <= 0;
      m_axi_rid_reg <= 0;
    end
    else
    begin
      m_axi_bid_reg <= m_axi_bid_reg_next;
      m_axi_rid_reg <= m_axi_rid_reg_next;
    end
  end
  
  assign m_axi_bid_reg_next = (m_axi_bvalid && m_axi_bready) ? m_axi_bid : m_axi_bid_reg;
  assign m_axi_rid_reg_next = (m_axi_rvalid && m_axi_rready) ? m_axi_rid : m_axi_rid_reg;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_awvalid_reg <= 0;
      m_axi_wvalid_reg <= 0;
    end
    else
    begin
      m_axi_awvalid_reg <= m_axi_awvalid_next;
      m_axi_wvalid_reg <= m_axi_wvalid_next;
    end
  end
  
  always @(*)
  begin
    m_axi_awvalid_next = m_axi_awvalid_reg;
    m_axi_wvalid_next = m_axi_wvalid_reg;
    if(Mout_we_ram && !Mout_back_pressure_reg)
    begin
      m_axi_awvalid_next = 1;
      m_axi_wvalid_next = 1;
    end
    else
    begin
      if(m_axi_awready)
      begin
        m_axi_awvalid_next = 0;
      end
      if(m_axi_wready)
      begin
        m_axi_wvalid_next = 0;
      end
    end
  end
  
  assign m_axi_wvalid = m_axi_wvalid_reg;
  assign m_axi_awvalid = m_axi_awvalid_reg;
  
  reg [BITSIZE_m_axi_wdata - 1 : 0] m_axi_wdata_reg, m_axi_wdata_next;
  reg [BITSIZE_m_axi_wstrb - 1 : 0] m_axi_wstrb_reg, m_axi_wstrb_next;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_wdata_reg <= 0;
      m_axi_wstrb_reg <= 0;
    end
    else
    begin
      m_axi_wdata_reg <= m_axi_wdata_next;
      m_axi_wstrb_reg <= m_axi_wstrb_next;
    end
  end
  
  always @(*)
  begin
    m_axi_wdata_next = m_axi_wdata_reg;
    m_axi_wstrb_next = m_axi_wstrb_reg;
    if(Mout_we_ram && (!m_axi_wvalid_reg || m_axi_wready))
    begin
      m_axi_wdata_next = Mout_Wdata_ram << ((Mout_addr_ram % (BITSIZE_m_axi_wdata / 8)) * 8);
      m_axi_wstrb_next = ({BITSIZE_m_axi_wstrb{1'b1}} >> (BITSIZE_m_axi_wstrb - (Mout_data_ram_size >> 3)))
                         << (Mout_addr_ram % (BITSIZE_m_axi_wdata / 8));
    end
  end
  
  assign m_axi_wdata = m_axi_wdata_reg;
  assign m_axi_wstrb = m_axi_wstrb_reg;
  
  reg [BITSIZE_m_axi_awaddr - 1 : 0] m_axi_awaddr_reg, m_axi_awaddr_next;
  reg [BITSIZE_m_axi_awsize - 1 : 0] m_axi_awsize_reg, m_axi_awsize_next;
  reg [BITSIZE_m_axi_awid - 1 : 0] m_axi_awid_reg, m_axi_awid_next;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_awaddr_reg <= 0;
      m_axi_awid_reg <= 0;
      m_axi_awsize_reg <= 0;
    end
    else
    begin
      m_axi_awaddr_reg <= m_axi_awaddr_next;
      m_axi_awid_reg <= m_axi_awid_next;
      m_axi_awsize_reg <= m_axi_awsize_next;
    end
  end
  
  always @(*)
  begin
    if(Mout_we_ram && (!m_axi_awvalid_reg || m_axi_awready))
    begin
      m_axi_awaddr_next = Mout_addr_ram;
      m_axi_awid_next = Mout_tag;
      m_axi_awsize_next = size_next;
    end
    else
    begin
      m_axi_awaddr_next = m_axi_awaddr_reg;
      m_axi_awid_next = m_axi_awid_reg;
      m_axi_awsize_next = m_axi_awsize_reg;
    end
  end
  
  assign m_axi_awaddr = m_axi_awaddr_reg;
  assign m_axi_awid = m_axi_awid_reg;
  assign m_axi_awsize = m_axi_awsize_reg;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_arvalid_reg <= 0;
    end
    else
    begin
      m_axi_arvalid_reg <= m_axi_arvalid_next;
    end
  end
  
  always @(*)
  begin
    m_axi_arvalid_next = m_axi_arvalid_reg;
    if(Mout_oe_ram && !Mout_back_pressure_reg)
    begin
      m_axi_arvalid_next = 1;
    end
    else if(m_axi_arready)
    begin
      m_axi_arvalid_next = 0;
    end
  end
  
  assign m_axi_arvalid = m_axi_arvalid_reg;
  
  reg [BITSIZE_m_axi_araddr - 1 : 0] m_axi_araddr_reg, m_axi_araddr_next;
  reg [BITSIZE_m_axi_arsize - 1 : 0] m_axi_arsize_reg, m_axi_arsize_next;
  reg [BITSIZE_m_axi_awid - 1 : 0] m_axi_arid_reg, m_axi_arid_next;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_araddr_reg <= 0;
      m_axi_arid_reg <= 0;
      m_axi_arsize_reg <= 0;
    end
    else
    begin
      m_axi_araddr_reg <= m_axi_araddr_next;
      m_axi_arid_reg <= m_axi_arid_next;
      m_axi_arsize_reg <= m_axi_arsize_next;
    end
  end
  
  always @(*)
  begin
    m_axi_araddr_next = m_axi_araddr_reg;
    m_axi_arid_next = m_axi_arid_reg;
    m_axi_arsize_next = m_axi_arsize_reg;
    if(Mout_oe_ram && (!m_axi_arvalid_reg || m_axi_arready))
    begin
      m_axi_araddr_next = Mout_addr_ram;
      m_axi_arid_next = Mout_tag;
      m_axi_arsize_next = size_next;
    end
  end
  
  assign m_axi_araddr = m_axi_araddr_reg;
  assign m_axi_arid = m_axi_arid_reg;
  assign m_axi_arsize = m_axi_arsize_reg;
  
  // Preserve the byte lane for each pending read, including out-of-order responses.
  reg [BYTE_OFFSET_BITS - 1 : 0] read_byte_offset_reg [0 : (2 ** BITSIZE_Mout_tag) - 1];
  
  always @(posedge clock)
  begin
    if(Mout_oe_ram && !Mout_back_pressure_reg)
    begin
      read_byte_offset_reg[Mout_tag] <= Mout_addr_ram % BYTES_PER_WORD;
    end
  end
  
  reg M_DataRdy_reg;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      M_DataRdy_reg <= 0;
    end
    else
    begin
      M_DataRdy_reg <= M_back_pressure || double_answer_first_next || double_answer_second_next;
    end
  end
  
  assign M_DataRdy = (m_axi_bvalid && m_axi_bready) || (m_axi_rvalid && m_axi_rready) || M_DataRdy_reg;
  
  reg [BITSIZE_M_Rdata_ram - 1 : 0] M_Rdata_ram_reg;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      M_Rdata_ram_reg <= 0;
    end
    else if(M_back_pressure || double_answer_first_next || double_answer_second_next)
    begin
      M_Rdata_ram_reg <= M_Rdata_ram;
    end
    else
    begin
      M_Rdata_ram_reg <= 0;
    end
  end
  
  assign M_Rdata_ram = m_axi_rvalid & m_axi_rready ? (m_axi_rdata >> (read_byte_offset_reg[m_axi_rid] * 8)) : M_Rdata_ram_reg;
  
  reg m_axi_bready_reg;
  reg m_axi_rready_reg;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      m_axi_rready_reg <= 0;
      m_axi_bready_reg <= 0;
    end
    else if(M_back_pressure)
    begin
      m_axi_rready_reg <= 0;
      m_axi_bready_reg <= 0;
    end
    else if(double_answer_first_next || double_answer_second_next)
    begin
      m_axi_bready_reg <= 0;
      m_axi_rready_reg <= 0;
    end
    else
    begin
      m_axi_rready_reg <= 1;
      m_axi_bready_reg <= 1;
    end
  end
  
  assign m_axi_bready = m_axi_bready_reg;
  assign m_axi_rready = m_axi_rready_reg;
  
  reg [BITSIZE_M_tag - 1 : 0] M_tag_reg, M_tag_next;
  
  always @(posedge clock )
  begin
    if(reset == 1'b0)
    begin
      M_tag_reg <= 0;
      double_answer_first <= 0;
      double_answer_second <= 0;
    end
    else
    begin
      M_tag_reg <= M_tag_next;
      double_answer_first <= double_answer_first_next;
      double_answer_second <= double_answer_second_next;
    end
  end
  
  assign double_answer_first_next = (M_back_pressure && (m_axi_rready && m_axi_rvalid && m_axi_bready && m_axi_bvalid)) ||
      (M_back_pressure && double_answer_first);
  assign double_answer_second_next = (m_axi_rready && m_axi_rvalid && m_axi_bready && m_axi_bvalid) ||
      (!double_answer_first_next && double_answer_first) || (M_back_pressure && double_answer_second);
  
  always @(*)
  begin
    if(M_back_pressure_old)
    begin
      M_tag_next = M_tag_reg;
    end
    else if(double_answer_first)
    begin
      M_tag_next = m_axi_rid_reg;
    end
    else if(double_answer_second)
    begin
      M_tag_next = m_axi_bid_reg;
    end
    else if(m_axi_rvalid && m_axi_rready)
    begin
      M_tag_next = m_axi_rid;
    end
    else if(m_axi_bvalid && m_axi_bready)
    begin
      M_tag_next = m_axi_bid;
    end
    else
    begin
      M_tag_next = 0;
    end
  end
  
  assign M_tag = M_tag_next;
  
  // synthesis translate_off
  always @(posedge clock)
  begin
    if(m_axi_bresp != 0 || m_axi_rresp != 0)
    begin
      $display("ERROR: Sim: Abort incorret AXI answer from slave ");
      $finish;
    end
  end
  // synthesis translate_on

endmodule
`endif


