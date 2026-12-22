"""Regression checks for the archived Icarus logs and experiment definitions."""
import json
import unittest

if __package__:
    from . import collect, run_unified as run
else:
    import collect
    import run_unified as run


class TranscriptTests(unittest.TestCase):
    def setUp(self):
        self.switch = (run.MC / "results/unified-check/switch/vvp.log").read_text()
        self.args = run.cases("quick")["switch"]

    def test_control_cases(self):
        rows = collect.decode("switch", self.switch, self.args)
        self.assertEqual([r["cores"] for r in rows], [1, 2, 4])
        for name in ("bad1", "bad2"):
            bad = (run.MC / "results/unified-check" / name / "vvp.log").read_text()
            self.assertEqual(collect.decode(name, bad, run.cases("quick")[name]), [])
            with self.assertRaises(ValueError):
                collect.decode(name, bad.replace("mismatch", "timeout"), [])

    def test_exit_zero_is_not_a_pass(self):
        for a, b in (("active=936", "active=935"), ("active=936", "active=936 active=936"),
                     ("+LIMIT=4", "+LIMIT=8"), ("EXIT_CODE: 0", "EXIT_CODE: 1"),
                     ("rejected=12", "rejected=11"), ("PASS unified", "FATAL: unexpected\nPASS unified"),
                     ("JOB mode=1", "mode=1")):
            with self.subTest(a=a, b=b), self.assertRaises(ValueError):
                collect.decode("switch", self.switch.replace(a, b), self.args)

    def test_suite_coverage(self):
        self.assertEqual(run.cases("main") | run.cases("long"), run.cases("all"))
        self.assertEqual(len(run.cases("edge")), 8)
        self.assertEqual(len(run.cases("all")), 15)
        for name, flags in run.cases("edge").items():
            trace, n = name.split("-")
            mode, p, o = run.EDGE[trace]
            layer = collect.LAYERS[mode]
            counters = collect.predict(layer, int(n), 3, p, o)
            cmd = json.dumps(["vvp", "-N", "../sim.vvp", "+DATA=../data", *flags])
            job = f"JOB mode={mode} cores={n} tiles={layer.tiles} "
            job += " ".join(f"{k}={v}" for k, v in counters.items())
            text = f"{cmd}\n{job}\nPASS unified rejected=0\nEXIT_CODE: 0\n"
            self.assertEqual(collect.decode(name, text, flags)[0]["layer"], layer.name)

    def test_tag_is_local(self):
        for bad in ("", "unified-..", "unified-../overwrite", "unified-x/y", "foo"):
            with self.assertRaises(ValueError):
                run.workdir(bad)


if __name__ == "__main__":
    unittest.main()
