"""Unit tests for fpga/scripts/prepare_course_quartus.py and summarize_quartus.py (no Quartus needed).

  python -B -m unittest -v verification.tests.test_prepare_course_quartus
"""
from __future__ import annotations

from pathlib import Path
import json
import re
import shutil
import tempfile
import unittest

from fpga.scripts import prepare_course_quartus as pcq

ROOT = pcq.ROOT
CORELET = ROOT / "hardware/rtl/corelet.v"


class Sandbox:
    """Copy the Quartus/constraint templates and the corelet.f files to a temp dir for mutation."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="part5_test_"))
        self.quartus = self.tmp / "quartus"
        self.constraints = self.tmp / "constraints"
        self.rtl = self.tmp / "rtl"
        shutil.copytree(pcq.QUARTUS_DIR, self.quartus)
        shutil.copytree(pcq.CONSTRAINTS_DIR, self.constraints)
        self.rtl.mkdir()
        for f in pcq.read_filelist():
            shutil.copy2(f, self.rtl / f.name)

    def mutate(self, rel, old, new):
        path = self.tmp / rel
        text = path.read_text(encoding="utf-8")
        assert old in text, (rel, old)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def build(self):
        return pcq.build(rtl_dir=self.rtl, quartus_dir=self.quartus, constraints_dir=self.constraints)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class PortDerivationTests(unittest.TestCase):
    def test_ports_derived_from_rtl(self):
        params, ports = pcq.read_ports(CORELET)
        self.assertEqual(params, {"bw": 4, "psum_bw": 32, "row": 8, "col": 8, "FIFO_DEPTH": 16})
        got = [(p["name"], p["direction"], p["width"]) for p in ports]
        self.assertEqual(got, [("clk", "input", 1), ("reset", "input", 1), ("inst", "input", 34),
                               ("Q_xmem", "input", 32), ("Q_pmem", "input", 256), ("D_pmem", "output", 256),
                               ("acc_clear", "input", 1), ("sfu_relu", "input", 1),
                               ("pmem_write_sel", "input", 2), ("psum_shift", "input", 1),
                               ("pmem_write_ready", "output", 1),
                               ("ofifo_valid", "output", 1), ("sfp_out", "output", 256),
                               ("array_busy", "output", 1), ("l0_ready", "output", 1),
                               ("l0_full", "output", 1), ("ififo_ready", "output", 1),
                               ("ififo_full", "output", 1), ("error", "output", 1)])

    def test_parameter_expression_widths(self):
        params = {"bw": 4, "row": 8, "psum_bw": 32, "col": 8}
        self.assertEqual(pcq.eval_width_expr("bw*row-1", params), 31)
        self.assertEqual(pcq.eval_width_expr("psum_bw*col-1", params), 255)
        self.assertEqual(pcq.eval_width_expr("(psum_bw*col)/2-1", params), 127)
        with self.assertRaisesRegex(ValueError, "Unknown parameter"):
            pcq.eval_width_expr("bw*rows-1", params)
        with self.assertRaisesRegex(ValueError, "Unsupported range expression"):
            pcq.eval_width_expr("$clog2(bw)", params)

    def test_classification_counts(self):
        _, ports = pcq.read_ports(CORELET)
        cls = pcq.classify(ports)
        inputs = 1 + 34 + 32 + 256 + 1 + 1 + 2 + 1      # reset inst Q_xmem Q_pmem acc_clear sfu_relu sel shift
        outputs = 256 + 1 + 1 + 256 + 1 + 2 + 2 + 1     # D_pmem ready ofifo_valid sfp_out busy l0 x2 ififo x2 error
        self.assertEqual(len(cls["virtual"]), inputs + outputs)
        self.assertEqual(len(cls["virtual"]), 848)
        self.assertEqual(len(cls["toggle"]), inputs - 1)
        self.assertEqual(len(cls["toggle"]), 327)
        self.assertEqual(cls["inactive"], ["reset"])
        self.assertNotIn("clk", cls["virtual"])
        self.assertIn("pmem_write_sel[1]", cls["toggle"])
        self.assertIn("acc_clear", cls["toggle"])
        self.assertIn("psum_shift", cls["toggle"])
        self.assertNotIn("error", cls["toggle"])
        self.assertTrue(all("*" not in b for b in cls["virtual"] + cls["toggle"]))
        self.assertEqual(len(set(cls["virtual"])), len(cls["virtual"]))

    def test_new_rtl_port_appears_without_editing_config(self):
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "output wire                       ofifo_valid,",
                      "output wire                       ofifo_valid,\n    input  wire [row-1:0] dbg_in,")
            _, generated, summary = sb.build()
            self.assertIn("dbg_in[7]", generated["ports.tcl"])
            self.assertIn("dbg_in[*]", generated["corelet.sdc"])
            self.assertEqual(summary["counts"]["toggle_20pct_input_bits"], 327 + 8)
        finally:
            sb.close()

    def test_inout_and_missing_reset_rejected(self):
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "input  wire                       sfu_relu,",
                      "inout  wire                       sfu_relu,")
            with self.assertRaisesRegex(ValueError, "Unsupported or duplicate port"):
                sb.build()
        finally:
            sb.close()
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "input  wire                       reset,",
                      "input  wire                       rst,")
            with self.assertRaisesRegex(ValueError, "Required port missing"):
                sb.build()
        finally:
            sb.close()


class RtlClosureTests(unittest.TestCase):
    def test_repository_closure_excludes_command_corelet(self):
        # The output-stationary corelet uses os_mac_tile/os_mac_array and IFIFO. The
        # weight-stationary array stays in the filelist only for the command corelet.
        files, _, summary = pcq.build()
        self.assertEqual([f.name for f in files], ["mac.v", "os_mac_tile.v", "os_mac_array.v", "fifo_sync.v",
                                                   "l0.v", "ififo.v", "ofifo.v", "sfu.v", "corelet.v"])
        self.assertEqual(summary["rtl_excluded_from_filelist"],
                         ["hardware/rtl/pe/mac_tile.v", "hardware/rtl/array/mac_array.v",
                          "hardware/rtl/command_corelet.v"])
        self.assertEqual(summary["rtl_closure"], [f.name for f in files])

    def test_port_connections_are_not_instantiations(self):
        tmp = Path(tempfile.mkdtemp(prefix="part5_closure_"))
        try:
            (tmp / "leaf.v").write_text("module leaf(input wire a, output wire y); assign y = a; endmodule\n")
            (tmp / "l0.v").write_text("module l0(input wire a, output wire y); assign y = a; endmodule\n")
            (tmp / "other.v").write_text("module other(input wire a); leaf u(.a(a), .y()); endmodule\n")
            (tmp / "top.v").write_text(
                "module top(input wire a, output wire y, output wire z);\n"
                "  // other u_other(.a(a));\n"
                "  wire l0_ready;\n"
                "  leaf #() u_leaf (.a(a), .y(l0_ready));\n"
                "  sink s (.l0_ready(l0_ready), .z(z));\n"
                "  assign y = l0_ready;\n"
                "endmodule\n")
            files = [tmp / n for n in ("leaf.v", "l0.v", "other.v", "top.v")]
            closure, excluded = pcq.module_closure(files, top="top")
            self.assertEqual([f.name for f in closure], ["leaf.v", "top.v"])
            self.assertEqual([f.name for f in excluded], ["l0.v", "other.v"])
            with self.assertRaisesRegex(ValueError, "Top module"):
                pcq.module_closure(files, top="missing")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_include_in_closure_rejected(self):
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "`default_nettype none", "`default_nettype none\n`include \"core_commands.vh\"")
            with self.assertRaisesRegex(ValueError, "include"):
                sb.build()
        finally:
            sb.close()


class ConfigValidationTests(unittest.TestCase):
    def mutate_and_check(self, rel, old, new, expected):
        sb = Sandbox()
        try:
            sb.mutate(rel, old, new)
            with self.assertRaisesRegex(ValueError, expected):
                sb.build()
        finally:
            sb.close()

    def test_repository_config_valid(self):
        files, generated, summary = pcq.build()
        self.assertEqual(len(files), 9)
        self.assertEqual(summary["part"], "EP4CGX150DF31I7AD")
        self.assertNotIn("@", generated["corelet.sdc"])
        self.assertEqual(set(generated), {"compile.tcl", "corelet.sdc", "ports.tcl", "reg2reg_sta.tcl"})

    def test_missing_min_delay_rejected(self):
        self.mutate_and_check("constraints/corelet.sdc", "set_input_delay -clock corelet_clk -min",
                              "#set_input_delay -clock corelet_clk -min", "input min")

    def test_missing_output_max_rejected(self):
        self.mutate_and_check("constraints/corelet.sdc", "set_output_delay -clock corelet_clk -max",
                              "#set_output_delay -clock corelet_clk -max", "output max")

    def test_clock_period_change_rejected(self):
        self.mutate_and_check("constraints/corelet.sdc", "-period 20.000", "-period 10.000", "clock period")

    def test_part_suffix_substitution_rejected(self):
        self.mutate_and_check("quartus/compile.tcl", "set part EP4CGX150DF31I7AD", "set part EP4CGX150DF31I7",
                              "Fixed target")

    def test_version_gate_required(self):
        self.mutate_and_check("quartus/compile.tcl", "Required Quartus Prime 19.1", "Required Quartus", "19.1")

    def test_thread_limit_enforced(self):
        self.mutate_and_check("quartus/compile.tcl", "NUM_PARALLEL_PROCESSORS 4", "NUM_PARALLEL_PROCESSORS 8",
                              "NUM_PARALLEL_PROCESSORS")

    def test_wildcard_power_target_rejected(self):
        self.mutate_and_check("quartus/compile.tcl", "POWER_STATIC_PROBABILITY 0.5 -to $port",
                              "POWER_STATIC_PROBABILITY 0.5 -to inst[*]", "Wildcard POWER target")


class PackageTests(unittest.TestCase):
    def test_package_contents_and_manifest(self):
        tmp = Path(tempfile.mkdtemp(prefix="part5_pkg_"))
        try:
            files, generated, summary = pcq.build()
            out = tmp / "pkg"
            manifest = pcq.write_package(out, files, generated, summary)
            for name in ("compile.tcl", "corelet.sdc", "ports.tcl", "reg2reg_sta.tcl", "manifest.json",
                         "rtl/corelet.v", "rtl/os_mac_array.v", "rtl/ififo.v"):
                self.assertTrue((out / name).is_file(), name)
            self.assertFalse((out / "rtl/command_corelet.v").exists())
            self.assertFalse((out / "rtl/mac_array.v").exists())
            self.assertEqual(json.loads((out / "manifest.json").read_text())["counts"], manifest["counts"])
            self.assertEqual(manifest["rtl_sources"]["mac.v"], "hardware/rtl/pe/mac.v")
            ports_tcl = (out / "ports.tcl").read_text()
            toggle = re.search(r"set course_toggle_inputs \{([^}]*)\}", ports_tcl).group(1).split()
            self.assertEqual(len(toggle), 327)
            self.assertNotIn("reset", toggle)
            rtl = re.search(r"set course_rtl_files \{([^}]*)\}", ports_tcl).group(1).split()
            self.assertEqual(sorted(rtl), sorted(p.name for p in (out / "rtl").iterdir()))
            with self.assertRaisesRegex(ValueError, "Refusing to reuse"):
                pcq.write_package(out, files, generated, summary)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class SummarizerTests(unittest.TestCase):
    SAMPLE = """
+--------------------------------------------------+
; Slow 1200mV 100C Model Fmax Summary              ;
+-----------+-----------------+-------------+------+
; Fmax      ; Restricted Fmax ; Clock Name  ; Note ;
+-----------+-----------------+-------------+------+
; 98.16 MHz ; 98.16 MHz       ; corelet_clk ;      ;
+-----------+-----------------+-------------+------+

Warning (215007): Toggle Rate Percentage assignments on certain nodes are ignored
    Warning (215008): Toggle Rate Percentage assignment on "inst[7]" is ignored
"""

    def test_table_and_message_parsing(self):
        from fpga.scripts import summarize_quartus as sq
        t = sq.parse_tables(self.SAMPLE)
        self.assertEqual(t["Slow 1200mV 100C Model Fmax Summary"][1][:3], ["98.16 MHz", "98.16 MHz", "corelet_clk"])
        self.assertEqual(sq.mhz("98.16 MHz"), 98.16)
        self.assertEqual([m[1] for m in sq.messages(self.SAMPLE)], ["215007", "215008"])


if __name__ == "__main__":
    unittest.main()
