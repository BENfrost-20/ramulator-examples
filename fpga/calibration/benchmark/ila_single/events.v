// Notify each accepted HBM read request and the corresponding first response.
(* keep_hierarchy = "yes" *)
module ramcal_single_events (
    input c_clk, input c_resetn, input a_clk,
    input arvalid, input arready, input rvalid, input rready, input rlast,
    output seen_ar, output seen_r, output invalid
);
    wire ar = arvalid && arready;
    wire r = rvalid && rready;
    reg ar_event = 0, r_event = 0;
    reg ar_toggle = 0, r_toggle = 0;
    reg [3:0] ar_guard = 0, r_guard = 0;
    reg pending = 0, bad = 0;

    always @(posedge c_clk) begin
        ar_event <= c_resetn && ar;
        r_event <= c_resetn && r;
        // Hold the toggles across controller resets to avoid a false event.
        ar_toggle <= ar_toggle ^ ar_event;
        r_toggle <= r_toggle ^ r_event;
        if (ar_guard != 0) ar_guard <= ar_guard - 1'b1;
        if (r_guard != 0) r_guard <= r_guard - 1'b1;
        if (!c_resetn) begin
            if (pending) bad <= 1;
            pending <= 0;
        end else begin
            if (ar) begin
                ar_guard <= 15;
                pending <= 1;
                if (ar_guard != 0 || pending) bad <= 1;
            end
            if (r) begin
                r_guard <= 15;
                pending <= 0;
                if (r_guard != 0 || !pending) bad <= 1;
            end
            if (rvalid && (!rready || !rlast)) bad <= 1;
        end
    end

    wire ar_sync, r_sync;
    xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) ar_cross (
        .src_clk(c_clk), .src_in(ar_toggle), .dest_clk(a_clk), .dest_out(ar_sync));
    xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) r_cross (
        .src_clk(c_clk), .src_in(r_toggle), .dest_clk(a_clk), .dest_out(r_sync));
    xpm_cdc_single #(.DEST_SYNC_FF(2), .INIT_SYNC_FF(1), .SRC_INPUT_REG(0)) bad_cross (
        .src_clk(c_clk), .src_in(bad), .dest_clk(a_clk), .dest_out(invalid));

    reg last_ar = 0, last_r = 0;
    always @(posedge a_clk) begin
        last_ar <= ar_sync;
        last_r <= r_sync;
    end
    assign seen_ar = ar_sync ^ last_ar;
    assign seen_r = r_sync ^ last_r;
endmodule
