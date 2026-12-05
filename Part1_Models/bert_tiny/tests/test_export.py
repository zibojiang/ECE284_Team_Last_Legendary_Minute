"""Export of op cases and the closed-loop replay, on one short sentence.

No checkpoint of a trained model: a random model with the BERT-tiny shapes. The
RTL runner is replaced by a mirror tree whose actual.txt files are copies of
psum.txt; the negative control changes one value by +1.
"""

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

os.environ.setdefault("HF_HUB_OFFLINE", "1")
os.environ.setdefault("HF_DATASETS_OFFLINE", "1")
NLP = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(NLP))
sys.path.insert(0, str(NLP / "scripts"))

import numpy as np  # noqa: E402
import torch  # noqa: E402

import replay_from_rtl  # noqa: E402
from nlpmap import data as D  # noqa: E402
from nlpmap import export as E  # noqa: E402
from nlpmap import model as M  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from test_model import EXPECTED_OPS, random_model  # noqa: E402

TOKENS = 6
INDEX = 1


def tiny_task() -> D.TaskData:
    """Three random sentences (the exported one has TOKENS tokens) as an SST-2 stand-in."""
    gen = torch.Generator().manual_seed(7)
    ids = torch.randint(1, 200, (3, 12), generator=gen)
    lengths = torch.tensor([12, TOKENS, 9])
    ids = ids * (torch.arange(12)[None, :] < lengths[:, None])
    split = D.Split(ids, lengths, torch.tensor([0, 1, 0]))
    return D.TaskData("sst2", 2, 64, split, split, None)


def bump(path: Path, line: int = 0) -> None:
    """Add 1 to one value of a result file."""
    values = path.read_text(encoding="ascii").split()
    values[line] = str(int(values[line]) + 1)
    path.write_text("\n".join(values) + "\n", encoding="ascii")


class ExportReplayTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        root = Path(cls.tmp.name)
        cls.cases, cls.checkpoint = root / "cases", str(root / "model.pt")
        cls.model = random_model("all")
        M.save_checkpoint(cls.checkpoint, cls.model)
        cls.task = tiny_task()
        cls.manifest = E.export_sentence(cls.model, cls.task, INDEX, cls.cases, text="demo",
                                         checkpoint=cls.checkpoint, selection="test")
        cls.sentence = E.sentence_dir(cls.cases, "sst2", INDEX)

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def mirror(self, name: str) -> Path:
        sim = Path(self.tmp.name) / name
        self.assertEqual(E.make_fake_mirror(self.cases, sim), E.N_OPS)
        return sim

    def snapshot(self):
        return {str(p.relative_to(self.sentence)): p.read_bytes()
                for p in self.sentence.rglob("*") if p.is_file()}

    def replay(self, sim: Path, out: str = ""):
        with contextlib.redirect_stdout(io.StringIO()):
            code = replay_from_rtl.run("sst2", str(self.cases), str(sim), out, "")
        report = E.replay_sentence(self.model, self.sentence, sim / "sst2" / self.sentence.name)
        return code, report

    def test_layout_and_manifest(self):
        self.assertEqual(E.verify_sentence(self.cases, "sst2", INDEX), E.N_OPS)
        dirs = [p.name for p in P.list_cases(self.sentence)]
        self.assertEqual(dirs, ["%02d_%s" % (i, n) for i, n in enumerate(EXPECTED_OPS)])
        man = E.read_json(self.sentence / "sentence.json")
        self.assertEqual((man["T"], man["label"], man["split"]), (TOKENS, 1, "val"))
        self.assertEqual(len(man["tokens"]), TOKENS)
        self.assertEqual(man["total_useful_macs"],
                         sum(P.mac_count(o["T"], o["d_in"], o["d_out"]) for o in man["ops"]))
        case = P.read_case(self.sentence / "03_L0.h0.attn_scores")
        self.assertEqual((case.positions, case.d_in, case.d_out), (TOKENS, 64, TOKENS))
        self.assertEqual(case.meta["sentence"], INDEX)
        self.assertGreater(case.meta["scale"], 0.0)

    def test_export_is_idempotent(self):
        before = self.snapshot()
        (self.sentence / "stale.txt").write_text("x", encoding="ascii")
        E.export_sentence(self.model, self.task, INDEX, self.cases, text="demo",
                          checkpoint=self.checkpoint, selection="test")
        after = self.snapshot()
        self.assertEqual(before, after)

    def test_bias_taps(self):
        const = np.zeros(12, dtype=np.int64)
        self.assertEqual(E.bias_taps(const), (0, 0))
        const[9] = -P.BIAS_TAP_LIMIT - 1
        self.assertEqual(E.bias_taps(const), (2, 2))
        const[0] = 5
        self.assertEqual(E.bias_taps(const), (2, 3))

    def test_override_none_keeps_results(self):
        ids = self.task.val.sentence(INDEX)
        plain, records = self.model.capture(ids)
        seen = []
        same, again = self.model.capture(ids, override=lambda name, y: seen.append(name))
        self.assertEqual(seen, EXPECTED_OPS)
        self.assertTrue(torch.equal(plain, same))
        for a, b in zip(records, again):
            self.assertTrue(np.array_equal(a["y_int"], b["y_int"]))
        with self.assertRaises(ValueError):
            self.model(ids, None, mode="fake", override=lambda name, y: None)
        with self.assertRaises(ValueError):
            self.model.capture(ids, override=lambda name, y: y[:1])

    def test_replay_of_exact_results(self):
        out = str(Path(self.tmp.name) / "replay_ok.json")
        code, report = self.replay(self.mirror("sim_ok"), out)
        self.assertEqual(code, 0)
        self.assertTrue(report["ok"])
        self.assertEqual(report["ops_replaced"], E.N_OPS)
        self.assertEqual(report["ops_actual_equal_psum"], E.N_OPS)
        self.assertEqual(report["ops_input_equal_stored"], E.N_OPS)
        self.assertEqual(report["max_abs_logit_diff"], 0.0)
        self.assertEqual(report["prediction_rtl"], self.manifest["prediction_int"])
        self.assertTrue(E.read_json(out)["passed"])

    def test_replay_reports_a_wrong_logit(self):
        sim = self.mirror("sim_bad_logit")
        bump(sim / "sst2" / self.sentence.name / "21_classifier" / "actual.txt")
        code, report = self.replay(sim)
        self.assertEqual(code, 1)
        self.assertFalse(report["ok"])
        self.assertEqual(report["ops_actual_equal_psum"], E.N_OPS - 1)
        self.assertGreater(report["max_abs_logit_diff"], 0.0)
        self.assertEqual(report["ops"][21]["mismatching_values"], 1)

    def test_replay_reports_a_wrong_intermediate_value(self):
        sim = self.mirror("sim_bad_mid")
        bump(sim / "sst2" / self.sentence.name / "00_L0.q_proj" / "actual.txt", line=3)
        code, report = self.replay(sim)
        self.assertEqual(code, 1)
        self.assertFalse(report["ops"][0]["actual_equals_psum"])
        self.assertEqual(report["ops_replaced"], E.N_OPS)

    def test_replay_uses_upstream_results(self):
        """A changed op result must reach the inputs of the ops after it."""
        sim = self.mirror("sim_closed_loop")
        path = sim / "sst2" / self.sentence.name / "08_L0.ffn1" / "actual.txt"
        case = P.read_case(self.sentence / "08_L0.ffn1")
        path.write_text("\n".join(["0"] * case.y.size) + "\n", encoding="ascii")
        code, report = self.replay(sim)
        self.assertEqual(code, 1)
        self.assertTrue(report["ops"][8]["input_equals_stored"])
        self.assertFalse(report["ops"][9]["input_equals_stored"])

    def test_missing_or_malformed_actual_is_an_error(self):
        sim = self.mirror("sim_missing")
        target = sim / "sst2" / self.sentence.name / "05_L0.h0.attn_context" / "actual.txt"
        target.write_text("1\n2\n", encoding="ascii")
        code, report = self.replay(sim)
        self.assertEqual(code, 1)
        self.assertIn("expected", report["error"])
        target.unlink()
        code, report = self.replay(sim)
        self.assertEqual(code, 1)
        self.assertIn("missing", report["error"])


if __name__ == "__main__":
    unittest.main()
