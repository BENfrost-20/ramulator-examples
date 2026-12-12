"""Adapt the pinned Bambu AXI testbench to the archived controller profiles."""

from pathlib import Path


MODULE = "module TestbenchMEMAXIRamulatorIntegrated"
PARAMETERS = (
    "CONTROLLER_PERIOD", "READ_FORWARD", "READ_RETURN",
    "WRITE_FORWARD", "WRITE_RETURN", "CONTROLLER_READ_PIPELINE",
    "CONTROLLER_POSTED_WRITE", "A_WRITE_GAP", "CONTROLLER_WRITE_GAP",
)


def adapt(models):
    preamble, axi = models.split(MODULE, 1)

    def replace(before, after):
        nonlocal axi
        if axi.count(before) != 1:
            raise ValueError(f"Unexpected Bambu AXI model near {before!r}")
        axi = axi.replace(before, after, 1)

    replace("parameter AXI_PORT_ID = 0,",
            "parameter AXI_PORT_ID = 0,\n"
            + "".join(f"parameter longint unsigned {name} = 0,\n" for name in PARAMETERS))
    start = axi.index("function automatic [63:0] delay_ticks")
    stop = axi.index("bit frontend_edge = 0", start)
    axi = axi[:start] + Path(__file__).with_name("controller-timing.sv").read_text() + "\n" + axi[stop:]
    replace("memory_cycle_reg >= ar_return_due_reg", "axi_sample_time >= ar_return_due_reg")
    replace("memory_cycle_reg >= aw_return_due_reg", "axi_sample_time >= aw_return_due_reg")
    replace("always @(frontend_edge or memory_edge)", "always @(frontend_edge or memory_edge or controller_edge)")
    replace("  // The accelerator edge can fall between DRAM ticks.\n"
            "  automatic time now_ps = time'($realtime / 1ps);",
            "  automatic bit controller_step = controller_edge != controller_seen && !(reset == 1'b1);\n"
            "  automatic time axi_time = (longint'($realtime / 1fs) - CLOCK_ORIGIN_FS) * 9 / 1000;")
    replace("  memory_edge_seen = memory_edge;", "  memory_edge_seen = memory_edge;\n"
            "  controller_seen = controller_edge;")
    replace("else if(front_step || memory_step)", "else if(front_step || memory_step || controller_step)")
    replace("      memory_cycle_reg <= tick;\n      result = 0;",
            "      memory_cycle_reg <= tick;\n"
            "    end\n\n"
            "    if(controller_step)\n"
            "    begin\n"
            "      result = 0;")
    replace("tick + read_return", "controller_time + CONTROLLER_READ_PIPELINE * C_PERIOD + READ_RETURN")
    replace("        ar_driver_tag_reg[match_slot][match_beat] <= 0;",
            '        if ($test$plusargs("controller_trace"))\n'
            '          $display("CTRL R %0d", controller_time + CONTROLLER_READ_PIPELINE * C_PERIOD);\n'
            "        ar_driver_tag_reg[match_slot][match_beat] <= 0;")
    replace("now_ps >= ar_due_ps[slot]", "controller_time >= ar_due_ps[slot]")
    replace("          ar_issued_reg[slot] <= beat + 1;",
            '          if ($test$plusargs("controller_trace")) $display("CTRL AR %0d", controller_time);\n'
            "          ar_issued_reg[slot] <= beat + 1;")
    replace("      owner = -1;", """      for(scan = 0; scan < aw_count_reg; scan = scan + 1)
      begin
        slot = (aw_head_reg + scan) % C_AW;
        if(aw_controller_at[slot] == 0)
        begin
          if(controller_time >= aw_due_ps[slot]) begin
            aw_controller_at[slot] <= controller_time;
            if ($test$plusargs("controller_trace")) $display("CTRL AW %0d", controller_time);
          end
          break;
        end
      end
      owner = -1;""")
    replace("now_ps >= aw_due_ps[owner] &&\n         now_ps >= w_due_ps[w_head_reg]",
            "aw_controller_at[owner] != 0 &&\n"
            "         controller_time >= aw_controller_at[owner] + C_WRITE_DELAY &&\n"
            "         controller_time >= w_due_ps[w_head_reg]")
    replace("tick + write_return", "controller_time + CONTROLLER_POSTED_WRITE * C_PERIOD + WRITE_RETURN")
    replace("          aw_committed_reg[owner] <= beat + 1;",
            '          if ($test$plusargs("controller_trace")) $display("CTRL W %0d", controller_time);\n'
            "          aw_committed_reg[owner] <= beat + 1;")
    replace("            aw_complete_reg[owner] <= 1;",
            '            if ($test$plusargs("controller_trace"))\n'
            '              $display("CTRL B %0d", controller_time + CONTROLLER_POSTED_WRITE * C_PERIOD);\n'
            "            aw_complete_reg[owner] <= 1;")
    replace("now_ps + read_forward_ps", "axi_time + READ_FORWARD")
    replace("now_ps + write_forward_ps;\n      aw_complete_reg",
            "axi_time + AW_FORWARD;\n      aw_controller_at[aw_tail_reg] <= 0;\n      aw_complete_reg")
    replace("now_ps + write_forward_ps;", "axi_time + WRITE_FORWARD;")
    for channel in ("ar", "aw", "w"):
        axi = axi.replace(f"{channel}_due_ps", f"{channel}_due_time")
    return preamble + MODULE + axi
