`timescale 1ps/1ps
// Golden arrays below are software expectations only. Every preload/readback
// transaction goes through S_LOAD to the encrypted vendor memory subsystem.
module fpga_kernel_harness #(
  parameter AXI_ID_WIDTH=1, COMPILED_BENCHMARK=0,
  parameter [63:0] BASE_ADDR=4096, parameter GUARD_WORDS=64
)(input wire kernel_clk, resetn, ready, vcs_axi dut_axi, vcs_axi load_axi);
  `include "kernel_wiring.svh"
  string case_name, kernel_name, results_file, axi_file, vcd_file;
  integer mode=0, words=128, ops=128, stride=7, n=513;
  reg [31:0] seed=12345;
  integer fd=0, trace_fd=0, count, i, j, span, index, step, lane;
  reg [31:0] expected[], state, sample, golden, value, pattern, checksum, status, lo, hi;
  reg [63:0] core_cycles, drain_cycles;
  longint unsigned axi_reads=0, axi_writes=0, cycle=0;
  bit measure=0, failed=0, completed=0;
  reg [1:0] ready_sync=0;
  always @(posedge kernel_clk or negedge resetn)
    if (!resetn) ready_sync<=0; else ready_sync<={ready_sync[0],ready};

  reg [63:0] l_awaddr=0, l_araddr=0;
  reg [31:0] l_wdata=0;
  reg l_awvalid=0,l_wvalid=0,l_bready=0,l_arvalid=0,l_rready=0;
  assign load_axi.awaddr=l_awaddr; assign load_axi.araddr=l_araddr;
  assign load_axi.wdata=l_wdata;
  assign load_axi.awvalid=l_awvalid; assign load_axi.wvalid=l_wvalid;
  assign load_axi.bready=l_bready; assign load_axi.arvalid=l_arvalid; assign load_axi.rready=l_rready;
  assign load_axi.awid=0; assign load_axi.arid=0;
  assign load_axi.awlen=0; assign load_axi.arlen=0;
  assign load_axi.awsize=2; assign load_axi.arsize=2;
  assign load_axi.awburst=1; assign load_axi.arburst=1;
  assign load_axi.awlock=0; assign load_axi.arlock=0;
  assign load_axi.awcache=0; assign load_axi.arcache=0;
  assign load_axi.awprot=0; assign load_axi.arprot=0;
  assign load_axi.awqos=0; assign load_axi.arqos=0;
  assign load_axi.awregion=0; assign load_axi.arregion=0;
  assign load_axi.awuser=0; assign load_axi.aruser=0; assign load_axi.wuser=0;
  assign load_axi.wstrb=15; assign load_axi.wlast=1;

  task automatic write_control(input reg [7:0] address, input reg [31:0] data);
    @(negedge kernel_clk);
    ctl_awaddr=address; ctl_awvalid=1; ctl_wdata=data; ctl_wstrb=15; ctl_wvalid=1; ctl_bready=1;
    fork
      begin do @(posedge kernel_clk); while (ctl_awready !== 1); @(negedge kernel_clk); ctl_awvalid=0; end
      begin do @(posedge kernel_clk); while (ctl_wready !== 1); @(negedge kernel_clk); ctl_wvalid=0; end
      begin do @(posedge kernel_clk); while (ctl_bvalid !== 1);
        if (ctl_bresp !== 0) $fatal(1,"AXI-Lite write response");
        @(negedge kernel_clk); ctl_bready=0; end
    join
  endtask
  task automatic read_control(input reg [7:0] address, output reg [31:0] data);
    @(negedge kernel_clk); ctl_araddr=address; ctl_arvalid=1; ctl_rready=1;
    fork
      begin do @(posedge kernel_clk); while (ctl_arready !== 1); @(negedge kernel_clk); ctl_arvalid=0; end
      begin do @(posedge kernel_clk); while (ctl_rvalid !== 1);
        if (ctl_rresp !== 0) $fatal(1,"AXI-Lite read response");
        data=ctl_rdata; @(negedge kernel_clk); ctl_rready=0; end
    join
  endtask
  task automatic write32(input reg [63:0] address,input reg [31:0] data);
    if (measure) $fatal(1,"Loader active during measurement");
    @(negedge kernel_clk); l_awaddr=address; l_awvalid=1; l_wdata=data; l_wvalid=1;
    fork
      begin do @(posedge kernel_clk); while(load_axi.awready !== 1); @(negedge kernel_clk); l_awvalid=0; end
      begin do @(posedge kernel_clk); while(load_axi.wready !== 1); @(negedge kernel_clk); l_wvalid=0; end
    join
    do @(posedge kernel_clk); while(load_axi.bvalid !== 1);
    if(load_axi.bresp !== 0 || load_axi.bid !== 0) $fatal(1,"Preload B response");
    @(negedge kernel_clk); l_bready=1; @(posedge kernel_clk); @(negedge kernel_clk); l_bready=0;
  endtask
  task automatic read32(input reg [63:0] address,output reg [31:0] data);
    if (measure) $fatal(1,"Loader active during measurement");
    @(negedge kernel_clk); l_araddr=address; l_arvalid=1;
    do @(posedge kernel_clk); while(load_axi.arready !== 1);
    @(negedge kernel_clk); l_arvalid=0;
    do @(posedge kernel_clk); while(load_axi.rvalid !== 1);
    data=load_axi.rdata;
    if(load_axi.rresp !== 0 || load_axi.rid !== 0 || load_axi.rlast !== 1) $fatal(1,"Readback R response");
    @(negedge kernel_clk); l_rready=1; @(posedge kernel_clk); @(negedge kernel_clk); l_rready=0;
  endtask
  function automatic reg [31:0] xorshift32(input reg [31:0] x);
    x=x^(x<<13); x=x^(x>>17); x=x^(x<<5); return x;
  endfunction
  task automatic trace_event(input string event_name,input reg [63:0] address);
    if(trace_fd) $fdisplay(trace_fd,"{\"event\":\"%s\",\"axi_cycle\":%0d,\"time_ps\":%0t,\"axi_addr\":%0d}",event_name,cycle,$time,address);
  endtask
  always @(posedge kernel_clk) begin
    cycle<=cycle+1;
    if(measure) begin
      if(l_awvalid || l_wvalid || l_arvalid || l_rready || l_bready) $fatal(1,"Concurrent loader traffic");
      if(dut_axi.arvalid && dut_axi.arready) begin axi_reads++; trace_event("AR",dut_axi.araddr); end
      if(dut_axi.awvalid && dut_axi.awready) begin axi_writes++; trace_event("AW",dut_axi.awaddr); end
      if(dut_axi.rvalid && dut_axi.rready) trace_event("R",0);
      if(dut_axi.wvalid && dut_axi.wready) trace_event("W",0);
      if(dut_axi.bvalid && dut_axi.bready) trace_event("B",0);
      if((dut_axi.rvalid && dut_axi.rready && dut_axi.rresp !== 0) ||
         (dut_axi.bvalid && dut_axi.bready && dut_axi.bresp !== 0)) failed=1;
    end
  end
  initial begin
    case_name=""; kernel_name=""; results_file="results.jsonl"; axi_file=""; vcd_file="";
    if(!$value$plusargs("CASE_NAME=%s",case_name) || !$value$plusargs("KERNEL=%s",kernel_name))
      $fatal(1,"CASE_NAME and KERNEL are required");
    void'($value$plusargs("MODE=%d",mode)); void'($value$plusargs("WORDS=%d",words));
    void'($value$plusargs("OPS=%d",ops)); void'($value$plusargs("STRIDE=%d",stride));
    void'($value$plusargs("SEED=%d",seed)); void'($value$plusargs("N=%d",n));
    void'($value$plusargs("RESULTS_FILE=%s",results_file)); void'($value$plusargs("AXI_FILE=%s",axi_file));
    if($value$plusargs("VCD_FILE=%s",vcd_file)) begin $dumpfile(vcd_file); $dumpvars; end
    if((COMPILED_BENCHMARK && kernel_name!="memory_benchmark") ||
       (!COMPILED_BENCHMARK && kernel_name!="memory_probe_single")) $fatal(1,"Kernel kind mismatch");
    if(words<4 || words>1048576 || (words&(words-1)) || ops<0 || mode<0 || mode>6 ||
       stride<0 || stride>=words || (mode==5 && stride>=words/2) || n<0 || n>1048576)
      $fatal(1,"Invalid bounded workload parameters");
    if(axi_file!="") begin trace_fd=$fopen(axi_file,"w"); if(!trace_fd) $fatal(1,"Cannot open AXI trace"); end
    wait(ready_sync[1]===1); repeat(16) @(negedge kernel_clk);
    count=COMPILED_BENCHMARK?words:n;
    expected=new[count];
    state=seed;
    if(COMPILED_BENCHMARK) begin
      for(i=0;i<words+32;i++) begin state=xorshift32(state); if(i>=16 && i<words+16) expected[i-16]=state; end
      if(mode==1) begin state=xorshift32(state); step=(state&(words-1))|1;
        for(i=0;i<words;i++) expected[i]=(i+step)%words; end
    end else for(i=0;i<n;i++) expected[i]=7*i+3;
    for(i=0;i<GUARD_WORDS;i++) begin
      write32(BASE_ADDR-4*GUARD_WORDS+4*i,32'ha5a5a5a5);
      write32(BASE_ADDR+4*count+4*i,32'ha5a5a5a5);
    end
    for(i=0;i<count;i++) write32(BASE_ADDR+4*i,expected[i]);
    // Exact oracle, independent of the hardware's index recurrence.
    golden=seed;
    if(COMPILED_BENCHMARK) begin
      span=(mode==5)?words/2:(mode==6)?words/4:words;
      step=(mode==1)?expected[0]:stride;
      for(i=0;i<ops;i++) begin
        index=((64'(seed%span)+64'(i)*64'(stride))%span);
        pattern=32'(seed)^(32'(i)*32'h9e3779b9);
        case(mode)
          0: golden=golden+expected[seed%span];
          1: golden=golden+32'((64'(seed%span)+(64'(i)+1)*64'(step))%words);
          2: golden=golden+expected[index];
          3: begin expected[index]=pattern; golden=golden+pattern; end
          4: begin lane=8*(i%4); sample=(pattern>>lane)&255;
            expected[index]=(expected[index]&~(32'hff<<lane))|(sample<<lane); golden=golden+sample; end
          5: begin golden=golden+expected[index]; expected[span+index]=pattern; end
          6: for(j=0;j<4;j++) golden=golden+expected[j*span+index];
        endcase
      end
    end else for(i=0;i<n;i++) expected[i]=(expected[i]^32'h13579bdf)+i;
    write_control(8'h20,BASE_ADDR[31:0]); write_control(8'h24,BASE_ADDR[63:32]);
    if(COMPILED_BENCHMARK) begin
      write_control(8'h40,words); write_control(8'h44,ops); write_control(8'h48,stride);
      write_control(8'h4c,seed); write_control(8'h50,mode);
    end else write_control(8'h10,n);
    @(negedge kernel_clk); measure=1;
    write_control(0,1);
    do begin read_control(0,status); if($isunknown(status) || status[3]) failed=1; end while(status[2:1]!==2'b11);
    read_control(8'h80,lo); read_control(8'h84,hi); core_cycles={hi,lo};
    read_control(8'h88,lo); read_control(8'h8c,hi); drain_cycles={hi,lo};
    checksum=0;
    if(COMPILED_BENCHMARK) begin read_control(8'h54,checksum); if(checksum !== golden) failed=1; end
    if(drain_cycles<core_cycles) failed=1;
    @(negedge kernel_clk); measure=0;
    for(i=0;i<count;i++) begin read32(BASE_ADDR+4*i,value); if(value !== expected[i]) failed=1; end
    for(i=0;i<GUARD_WORDS;i++) begin
      read32(BASE_ADDR-4*GUARD_WORDS+4*i,value); if(value !== 32'ha5a5a5a5) failed=1;
      read32(BASE_ADDR+4*count+4*i,value); if(value !== 32'ha5a5a5a5) failed=1;
    end
    fd=$fopen(results_file,"a"); if(!fd) $fatal(1,"Cannot open results file");
    $fdisplay(fd,"{\"case\":\"%s\",\"kernel\":\"%s\",\"functional_status\":\"%s\",\"core_cycles\":%0d,\"drain_cycles\":%0d,\"axi_reads\":%0d,\"axi_writes\":%0d,\"checksum\":%0d,\"mode\":%0d,\"words\":%0d,\"operations\":%0d,\"stride\":%0d,\"seed\":%0d,\"n\":%0d}",case_name,kernel_name,failed?"fail":"pass",core_cycles,drain_cycles,axi_reads,axi_writes,checksum,mode,words,ops,stride,$unsigned(seed),n);
    $fclose(fd); if(trace_fd) $fclose(trace_fd); completed=1;
    if(failed) $fatal(1,"Vendor kernel functional verification failed");
    $finish;
  end
  initial begin #1000000000000; $fatal(1,"Vendor simulation watchdog"); end
endmodule
