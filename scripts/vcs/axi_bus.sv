`timescale 1ps/1ps
// Signal bundle only: no memory storage, response generation, or latency model.
interface vcs_axi #(parameter DATA_WIDTH=32, ADDR_WIDTH=64, ID_WIDTH=1, LEN_WIDTH=8, LOCK_WIDTH=1);
  wire [ADDR_WIDTH-1:0] awaddr, araddr;
  wire [ID_WIDTH-1:0] awid, arid, bid, rid, wid;
  wire [LEN_WIDTH-1:0] awlen, arlen;
  wire [2:0] awsize, arsize;
  wire [1:0] awburst, arburst, bresp, rresp;
  wire [LOCK_WIDTH-1:0] awlock, arlock;
  wire [3:0] awcache, arcache, awprot_unused;
  wire [2:0] awprot, arprot;
  wire [3:0] awqos, arqos, awregion, arregion;
  wire awuser, aruser, wuser;
  wire awvalid, awready, arvalid, arready;
  wire [DATA_WIDTH-1:0] wdata, rdata;
  wire [DATA_WIDTH/8-1:0] wstrb;
  wire wlast, wvalid, wready, bvalid, bready, rlast, rvalid, rready;
endinterface
