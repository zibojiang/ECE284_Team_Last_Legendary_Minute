"""Local preflight rejection tests; these never invoke or certify Quartus."""
from pathlib import Path
import shutil
import tempfile
import unittest

from Part5_FPGA.scripts import prepare_course_quartus as pcq


class CourseQuartusInputTests(unittest.TestCase):
    def mutate_and_check(self, relative, old, new, expected):
        with tempfile.TemporaryDirectory() as tmp:
            config = Path(tmp) / "config"
            shutil.copytree(pcq.CONFIG, config)
            path = config / Path(relative).name
            text = path.read_text(encoding="utf-8")
            self.assertIn(old, text)
            path.write_text(text.replace(old, new, 1), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, expected):
                pcq.build(config_dir=config)

    def test_real_local_contract(self):
        _, generated, result = pcq.build()
        self.assertEqual(result["top"], "corelet")
        self.assertEqual(result["counts"]["toggle_20pct_input_bits"], 195)
        self.assertEqual(result["counts"]["virtual_pin_bits"], 453)
        self.assertNotIn("@CORELET_", generated["corelet.sdc"])

    def test_missing_min_delay_rejected(self):
        self.mutate_and_check("Part5_FPGA/config/corelet.sdc", "set_input_delay -clock corelet_clk -min", "#set_input_delay -clock corelet_clk -min", "input min")

    def test_sram_excluded_from_fpga_closure(self):
        files, _, _ = pcq.build()
        self.assertEqual(len(files), 6)
        self.assertNotIn("core.v", [p.name for p in files])
        self.assertFalse(any("sram" in p.stem for p in files))
        self.assertTrue(all(p.is_file() for p in files))

    def test_part_suffix_substitution_rejected(self):
        self.mutate_and_check("Part5_FPGA/config/compile.tcl", "set part EP4CGX150DF31I7AD", "set part EP4CGX150DF31I7", "Fixed target")


if __name__ == "__main__":
    unittest.main()
