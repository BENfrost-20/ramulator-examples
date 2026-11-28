`timescale 1ps/1ps
module u280_ddr_probe (
    input logic ui_clk, resetn, calibrated,
    output logic done,
    output logic awvalid, wvalid, bready,
    input logic awready, wready, bvalid, bid,
    input logic [1:0] bresp,
    output logic arvalid, rready,
    input logic arready, rvalid, rlast, rid,
    input logic [1:0] rresp,
    input logic [511:0] rdata
);
    // The read probe uses the first aligned line in DDR[0]. The vendor
    // controller receives full 64-byte beats as its narrow mode is disabled.
    localparam logic [63:0] KERNEL_ADDRESS = 64'h1000000100;
    localparam logic [31:0] WORD = 32'h12345678;
    logic kernel_clk = 0;
    always #5000 kernel_clk = ~kernel_clk;

    typedef enum {CALIBRATE, WRITE_LINE, WAIT_REQUEST, SEND_READ, WAIT_RESPONSE} ui_state_t;
    ui_state_t ui_state;
    logic aw_sent, w_sent, initialized, request, response;
    logic request_meta, request_ui;
    logic [31:0] returned_word;
    logic kernel_resetn = 0, reset_meta = 0;
    logic init_meta, init_kernel, response_meta, response_kernel;
    logic ar_pending, probe_arvalid, probe_arready, probe_rvalid, probe_rready;
    logic [63:0] araddr;
    logic [7:0] arlen;
    logic [2:0] arsize;
    logic arid;

    assign awvalid = ui_state == WRITE_LINE && !aw_sent;
    assign wvalid = ui_state == WRITE_LINE && !w_sent;
    assign bready = ui_state == WRITE_LINE && aw_sent && w_sent;
    assign arvalid = ui_state == SEND_READ;
    assign rready = ui_state == WAIT_RESPONSE;
    assign probe_arready = init_kernel && !ar_pending;
    assign probe_rvalid = ar_pending && response_kernel == request;

    // One outstanding request keeps the bundled return data stable until
    // the two-stage response synchronizer has crossed the clock boundary.
    always @(posedge ui_clk) begin
        if (!resetn) begin
            ui_state <= CALIBRATE;
            aw_sent <= 0;
            w_sent <= 0;
            initialized <= 0;
            request_meta <= 0;
            request_ui <= 0;
            response <= 0;
            returned_word <= 0;
        end else begin
            request_meta <= request;
            request_ui <= request_meta;
            case (ui_state)
                CALIBRATE: if (calibrated) ui_state <= WRITE_LINE;
                WRITE_LINE: begin
                    if (awvalid && awready) aw_sent <= 1;
                    if (wvalid && wready) w_sent <= 1;
                    if (bvalid && bready) begin
                        if (bresp !== 0 || bid !== 0) $fatal(1, "DDR4 preload failed");
                        initialized <= 1;
                        ui_state <= WAIT_REQUEST;
                    end
                end
                WAIT_REQUEST: if (request_ui != response) ui_state <= SEND_READ;
                SEND_READ: if (arready) ui_state <= WAIT_RESPONSE;
                WAIT_RESPONSE: if (rvalid) begin
                    if (rlast !== 1 || rid !== 0 || rresp !== 0 || rdata[31:0] !== WORD)
                        $fatal(1, "Invalid DDR4 read response: %h", rdata[31:0]);
                    returned_word <= rdata[31:0];
                    response <= request_ui;
                    ui_state <= WAIT_REQUEST;
                end
            endcase
        end
    end

    always @(posedge kernel_clk) begin
        reset_meta <= resetn === 1'b1;
        kernel_resetn <= reset_meta;
        if (!kernel_resetn) begin
            init_meta <= 0;
            init_kernel <= 0;
            response_meta <= 0;
            response_kernel <= 0;
            request <= 0;
            ar_pending <= 0;
        end else begin
            init_meta <= initialized;
            init_kernel <= init_meta;
            response_meta <= response;
            response_kernel <= response_meta;
            if (probe_arvalid && probe_arready) begin
                if (araddr !== KERNEL_ADDRESS || arlen !== 0 || arsize !== 2 || arid !== 0)
                    $fatal(1, "Invalid probe read request");
                request <= !request;
                ar_pending <= 1;
            end
            if (probe_rvalid && probe_rready) ar_pending <= 0;
        end
    end

    logic [7:0] ctrl_addr = 0;
    logic [31:0] ctrl_data = 0;
    logic ctrl_awvalid = 0, ctrl_wvalid = 0;
    logic ctrl_awready, ctrl_wready, ctrl_bvalid;
    logic [1:0] ctrl_bresp;
    fpga_kernel dut (
        .ap_clk(kernel_clk), .ap_rst_n(kernel_resetn),
        .s_axi_control_awaddr(ctrl_addr), .s_axi_control_awvalid(ctrl_awvalid),
        .s_axi_control_awready(ctrl_awready), .s_axi_control_wdata(ctrl_data),
        .s_axi_control_wstrb(4'hf), .s_axi_control_wvalid(ctrl_wvalid),
        .s_axi_control_wready(ctrl_wready), .s_axi_control_bresp(ctrl_bresp),
        .s_axi_control_bvalid(ctrl_bvalid), .s_axi_control_bready(1'b1),
        .s_axi_control_araddr(8'b0), .s_axi_control_arvalid(1'b0), .s_axi_control_rready(1'b0),
        .m_axi_0_arready(probe_arready), .m_axi_0_arvalid(probe_arvalid),
        .m_axi_0_araddr(araddr), .m_axi_0_arlen(arlen), .m_axi_0_arsize(arsize), .m_axi_0_arid(arid),
        .m_axi_0_rvalid(probe_rvalid), .m_axi_0_rready(probe_rready),
        .m_axi_0_rid(1'b0), .m_axi_0_rdata(returned_word), .m_axi_0_rresp(2'b0), .m_axi_0_rlast(1'b1),
        .m_axi_0_awready(1'b0), .m_axi_0_wready(1'b0), .m_axi_0_bid(1'b0),
        .m_axi_0_bresp(2'b0), .m_axi_0_bvalid(1'b0)
    );

    task automatic write_control(input logic [7:0] address, input logic [31:0] data);
        @(negedge kernel_clk);
        ctrl_addr = address;
        ctrl_data = data;
        ctrl_awvalid = 1;
        ctrl_wvalid = 1;
        while (ctrl_awvalid || ctrl_wvalid) begin
            bit aw_accepted, w_accepted;
            @(posedge kernel_clk);
            aw_accepted = ctrl_awvalid && ctrl_awready;
            w_accepted = ctrl_wvalid && ctrl_wready;
            @(negedge kernel_clk);
            if (aw_accepted) ctrl_awvalid = 0;
            if (w_accepted) ctrl_wvalid = 0;
        end
        do @(posedge kernel_clk); while (!ctrl_bvalid);
        if (ctrl_bresp !== 0) $fatal(1, "Probe control write failed");
    endtask

    integer csv, samples = 1000, warmup = 292, ar_count = 0, reads = 0;
    longint unsigned cycle = 0, origin, ar_cycle;
    string csv_path;
    always @(posedge kernel_clk) begin
        if (dut.start) origin = cycle + 1;
        if (probe_arvalid && probe_arready) begin
            ar_cycle = cycle - origin;
            ar_count++;
        end
        if (probe_rvalid) begin
            if (probe_rready !== 1 || ar_count != reads + 1 || cycle <= origin + ar_cycle)
                $fatal(1, "Invalid kernel AXI read timing");
            reads++;
            $fdisplay(csv, "%0d,%0d,%0d,%0d,%0d", reads, ar_cycle,
                      cycle - origin, cycle - origin, cycle - origin - ar_cycle);
        end
        cycle++;
    end

    initial begin
        done = 0;
        if ($value$plusargs("samples=%d", samples) && (samples < 1 || samples > 1000))
            $fatal(1, "Pass +samples=1..1000");
        if ($value$plusargs("warmup=%d", warmup) && warmup < 0)
            $fatal(1, "Pass a nonnegative +warmup");
        if (!$value$plusargs("csv=%s", csv_path)) $fatal(1, "Pass +csv=OUTPUT.csv");
        csv = $fopen(csv_path, "w");
        if (!csv) $fatal(1, "Cannot open latency CSV");
        $fdisplay(csv, "sample,ar_cycle,rvalid_cycle,r_cycle,latency_cycles");
        $display("DDR4_WAIT_CALIBRATION");
        wait (init_kernel === 1'b1);
        $display("DDR4_PRELOAD_PASS simulated_ps=%0d", $time);
        write_control(8'h20, KERNEL_ADDRESS[31:0]);
        write_control(8'h24, KERNEL_ADDRESS[63:32]);
        repeat (16 + warmup) @(negedge kernel_clk);
        write_control(8'h00, 1);
        wait (reads == samples);
        @(negedge kernel_clk);
        if (samples == 1000 && dut.error !== 0) $fatal(1, "Probe recorded a read error");
        $fclose(csv);
        done = 1;
        $display("DDR4_SPACED_READS_PASS samples=%0d simulated_ps=%0d", reads, $time);
        $finish;
    end

    initial begin
        #10000001000;
        $fatal(1, "U280 DDR4 watchdog");
    end
endmodule
