"""Unit tests for Part5_FPGA/scripts/prepare_course_quartus.py (no Quartus needed).

  python -B -m unittest -v Part5_FPGA.tests.test_prepare_course_quartus
"""
from __future__ import annotations

from pathlib import Path
import json
import re
import shutil
import tempfile
import unittest

from Part5_FPGA.scripts import prepare_course_quartus as pcq

ROOT = pcq.ROOT


class Sandbox:
    """Copy config/ and the corelet.f closure to a temp dir so tests can mutate them."""

    def __init__(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="part5_test_"))
        self.config = self.tmp / "config"
        self.rtl = self.tmp / "rtl"
        shutil.copytree(pcq.CONFIG, self.config)
        self.rtl.mkdir()
        for f in pcq.read_filelist():
            shutil.copy2(f, self.rtl / f.name)

    def mutate(self, rel, old, new):
        path = self.tmp / rel
        text = path.read_text(encoding="utf-8")
        assert old in text, (rel, old)
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def build(self):
        return pcq.build(rtl_dir=self.rtl, config_dir=self.config)

    def close(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class PortDerivationTests(unittest.TestCase):
    def test_ports_derived_from_rtl(self):
        params, ports = pcq.read_ports(ROOT / "Part2_RTL/rtl/corelet.v")
        self.assertEqual(params, {"bw": 4, "psum_bw": 16, "col": 8, "row": 8, "ACT_UNSIGNED": 1})
        got = [(p["name"], p["direction"], p["width"]) for p in ports]
        self.assertEqual(got, [("clk", "input", 1), ("reset", "input", 1), ("inst", "input", 34),
                               ("inst_relu", "input", 1), ("xmem_q", "input", 32), ("pmem_q", "input", 128),
                               ("pmem_d", "output", 128), ("ofifo_valid", "output", 1),
                               ("sfp_out", "output", 128)])

    def test_parameter_expression_widths(self):
        params = {"bw": 4, "row": 8, "psum_bw": 16, "col": 8}
        self.assertEqual(pcq.eval_width_expr("bw*row-1", params), 31)
        self.assertEqual(pcq.eval_width_expr("(psum_bw*col)/2-1", params), 63)
        with self.assertRaisesRegex(ValueError, "Unknown parameter"):
            pcq.eval_width_expr("bw*rows-1", params)
        with self.assertRaisesRegex(ValueError, "Unsupported range expression"):
            pcq.eval_width_expr("$clog2(bw)", params)

    def test_classification_counts(self):
        _, ports = pcq.read_ports(ROOT / "Part2_RTL/rtl/corelet.v")
        cls = pcq.classify(ports)
        self.assertEqual(len(cls["virtual"]), 1 + 34 + 1 + 32 + 128 + 128 + 1 + 128)
        self.assertEqual(len(cls["toggle"]), 34 + 1 + 32 + 128)
        self.assertEqual(cls["inactive"], ["reset"])
        self.assertNotIn("clk", cls["virtual"])
        self.assertTrue(all("*" not in b for b in cls["virtual"] + cls["toggle"]))
        self.assertEqual(len(set(cls["virtual"])), len(cls["virtual"]))

    def test_new_rtl_port_appears_without_editing_config(self):
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "output wire ofifo_valid,", "output wire ofifo_valid,\n    input  wire [row-1:0] dbg_in,")
            _, generated, summary = sb.build()
            self.assertIn("dbg_in[7]", generated["ports.tcl"])
            self.assertIn("dbg_in[*]", generated["corelet.sdc"])
            self.assertEqual(summary["counts"]["toggle_20pct_input_bits"], 195 + 8)
        finally:
            sb.close()

    def test_inout_and_missing_reset_rejected(self):
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "input  wire inst_relu,", "inout  wire inst_relu,")
            with self.assertRaisesRegex(ValueError, "Unsupported or duplicate port"):
                sb.build()
        finally:
            sb.close()
        sb = Sandbox()
        try:
            sb.mutate("rtl/corelet.v", "input  wire reset,", "input  wire rst,")
            with self.assertRaisesRegex(ValueError, "Required port missing"):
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
        self.assertEqual(len(files), 6)
        self.assertEqual(summary["part"], "EP4CGX150DF31I7AD")
        self.assertNotIn("@", generated["corelet.sdc"])

    def test_missing_min_delay_rejected(self):
        self.mutate_and_check("config/corelet.sdc", "set_input_delay -clock corelet_clk -min",
                              "#set_input_delay -clock corelet_clk -min", "input min")

    def test_missing_output_max_rejected(self):
        self.mutate_and_check("config/corelet.sdc", "set_output_delay -clock corelet_clk -max",
                              "#set_output_delay -clock corelet_clk -max", "output max")

    def test_clock_period_change_rejected(self):
        self.mutate_and_check("config/corelet.sdc", "-period 20.000", "-period 10.000", "clock period")

    def test_part_suffix_substitution_rejected(self):
        self.mutate_and_check("config/compile.tcl", "set part EP4CGX150DF31I7AD", "set part EP4CGX150DF31I7",
                              "Fixed target")

    def test_version_gate_required(self):
        self.mutate_and_check("config/compile.tcl", "Required Quartus Prime 19.1", "Required Quartus", "19.1")

    def test_thread_limit_enforced(self):
        self.mutate_and_check("config/compile.tcl", "NUM_PARALLEL_PROCESSORS 4", "NUM_PARALLEL_PROCESSORS 8",
                              "NUM_PARALLEL_PROCESSORS")

    def test_wildcard_power_target_rejected(self):
        self.mutate_and_check("config/compile.tcl", "POWER_STATIC_PROBABILITY 0.5 -to $port",
                              "POWER_STATIC_PROBABILITY 0.5 -to inst[*]", "Wildcard POWER target")


class PackageTests(unittest.TestCase):
    def test_package_contents_and_manifest(self):
        tmp = Path(tempfile.mkdtemp(prefix="part5_pkg_"))
        try:
            files, generated, summary = pcq.build()
            out = tmp / "pkg"
            manifest = pcq.write_package(out, files, generated, summary)
            for name in ("compile.tcl", "corelet.sdc", "ports.tcl", "manifest.json", "rtl/corelet.v"):
                self.assertTrue((out / name).is_file(), name)
            self.assertEqual(json.loads((out / "manifest.json").read_text())["counts"], manifest["counts"])
            ports_tcl = (out / "ports.tcl").read_text()
            toggle = re.search(r"set course_toggle_inputs \{([^}]*)\}", ports_tcl).group(1).split()
            self.assertEqual(len(toggle), 195)
            self.assertNotIn("reset", toggle)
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
    Warning (215008): Toggle Rate Percentage assignment on "inst[3]" is ignored
"""

    def test_table_and_message_parsing(self):
        from Part5_FPGA.scripts import summarize_quartus as sq
        t = sq.parse_tables(self.SAMPLE)
        self.assertEqual(t["Slow 1200mV 100C Model Fmax Summary"][1][:3], ["98.16 MHz", "98.16 MHz", "corelet_clk"])
        self.assertEqual(sq.mhz("98.16 MHz"), 98.16)
        self.assertEqual([m[1] for m in sq.messages(self.SAMPLE)], ["215007", "215008"])


if __name__ == "__main__":
    unittest.main()
