"""Local preflight rejection tests; these never invoke or certify Quartus."""
from pathlib import Path
import shutil
import tempfile
import unittest

from Part5_FPGA.scripts.prepare_course_quartus import ROOT, SOURCES, validate_inputs


class CourseQuartusInputTests(unittest.TestCase):
    def mutate_and_check(self, relative, old, new, expected):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name in SOURCES:
                source = Path("Part2_RTL/rtl") / (name + ".v")
                (root / source).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / source, root / source)
            for name in ("corelet.sdc", "compile.tcl"):
                source = Path("Part5_FPGA/config") / name
                (root / source).parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(ROOT / source, root / source)
            path = root / relative
            text = path.read_text(encoding="utf-8")
            self.assertIn(old, text)
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, expected):
                validate_inputs(root)

    def test_real_local_contract(self):
        result = validate_inputs()
        self.assertEqual(result["status"], "LOCAL_INPUT_CHECKS_PASS")
        self.assertGreater(result["input_bits"] + result["output_bits"], 1000)

    def test_missing_min_delay_rejected(self):
        self.mutate_and_check("Part5_FPGA/config/corelet.sdc", "set_input_delay -clock corelet_clk -min", "#set_input_delay -clock corelet_clk -min", "input min")

    def test_added_sram_rejected(self):
        self.mutate_and_check("Part2_RTL/rtl/corelet.v", "endmodule", "course_sram unexpected_memory();\nendmodule", "SRAM/core")

    def test_part_suffix_substitution_rejected(self):
        self.mutate_and_check("Part5_FPGA/config/compile.tcl", "set part EP4CGX150DF31I7AD", "set part EP4CGX150DF31I7", "Fixed target")


if __name__ == "__main__":
    unittest.main()
