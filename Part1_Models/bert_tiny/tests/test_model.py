"""Checks of the quantized BERT-tiny: capture, the two forward modes, padding.

No network and no checkpoint: a randomly initialised model with the BERT-tiny
shapes (small vocabulary) and random token ids.
"""

import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np
import torch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import model as M  # noqa: E402
from nlpmap import primitive as P  # noqa: E402
from nlpmap import train_lib as T  # noqa: E402

VOCAB = 200
OP_TOLERANCE = 1e-5            # |scale * y_int - float_ref| per op (float32)

EXPECTED_OPS = [
    "L0.q_proj", "L0.k_proj", "L0.v_proj",
    "L0.h0.attn_scores", "L0.h1.attn_scores", "L0.h0.attn_context", "L0.h1.attn_context",
    "L0.o_proj", "L0.ffn1", "L0.ffn2",
    "L1.q_proj", "L1.k_proj", "L1.v_proj",
    "L1.h0.attn_scores", "L1.h1.attn_scores", "L1.h0.attn_context", "L1.h1.attn_context",
    "L1.o_proj", "L1.ffn1", "L1.ffn2",
    "pooler", "classifier",
]


def random_batch(seed, batch=6, length=24):
    """Random token ids with different sentence lengths: (ids, mask, lengths)."""
    gen = torch.Generator().manual_seed(seed)
    ids = torch.randint(1, VOCAB, (batch, length), generator=gen)
    lengths = torch.randint(5, length + 1, (batch,), generator=gen)
    lengths[0] = length
    mask = (torch.arange(length)[None, :] < lengths[:, None]).long()
    return ids * mask, mask, lengths


def random_model(groups="all", n_classes=2, seed=0, ffn_act="relu"):
    """Random model with non-trivial weights and biases, steps calibrated."""
    torch.manual_seed(seed)
    cfg = M.ModelConfig(n_classes=n_classes, vocab_size=VOCAB, max_position=64, dropout=0.1,
                        ffn_act=ffn_act, quant_groups=groups)
    model = M.QBertTiny(cfg)
    with torch.no_grad():
        for name, param in model.named_parameters():
            if "LayerNorm" in name or name.endswith("log_step"):
                continue
            param.normal_(0.0, 0.08)
    if cfg.quant_groups:
        model.calibrate([random_batch(100 + i)[:2] for i in range(4)])
    model.eval()
    return model


class Structure(unittest.TestCase):
    def test_parameter_names_follow_the_pretrained_checkpoint(self):
        model = random_model("none")
        names = set(model.state_dict().keys())
        for key in ("bert.embeddings.word_embeddings.weight",
                    "bert.embeddings.position_embeddings.weight",
                    "bert.embeddings.token_type_embeddings.weight",
                    "bert.embeddings.LayerNorm.weight",
                    "bert.encoder.layer.0.attention.self.query.weight",
                    "bert.encoder.layer.0.attention.self.key.bias",
                    "bert.encoder.layer.1.attention.self.value.weight",
                    "bert.encoder.layer.0.attention.output.dense.weight",
                    "bert.encoder.layer.0.attention.output.LayerNorm.bias",
                    "bert.encoder.layer.1.intermediate.dense.weight",
                    "bert.encoder.layer.1.output.dense.weight",
                    "bert.encoder.layer.1.output.LayerNorm.weight",
                    "bert.pooler.dense.weight", "classifier.weight", "classifier.bias"):
            self.assertIn(key, names)
        self.assertEqual(len(names), 41)                    # 39 encoder tensors + classifier
        sd = model.state_dict()
        self.assertEqual(tuple(sd["bert.encoder.layer.0.intermediate.dense.weight"].shape),
                         (512, 128))
        self.assertEqual(tuple(sd["bert.encoder.layer.0.output.dense.weight"].shape), (128, 512))

    def test_groups_create_only_their_quantizers(self):
        self.assertEqual(len(list(random_model("none").named_quantizers())), 0)
        self.assertEqual(len(list(random_model("linear").named_quantizers())), 20)
        self.assertEqual(len(list(random_model("attention").named_quantizers())), 8)
        self.assertEqual(len(list(random_model("head").named_quantizers())), 4)
        full = random_model("all")
        self.assertEqual(len(list(full.named_quantizers())), 32)
        self.assertTrue(full.all_steps_initialized())
        self.assertAlmostEqual(full.step_sizes()["L0.act_p"], 1.0 / 15.0, places=7)
        self.assertEqual(M.parse_groups("attention+linear"), ("linear", "attention"))
        with self.assertRaises(ValueError):
            M.parse_groups("linear,conv")

    def test_gelu_is_only_for_the_float_ffn(self):
        with self.assertRaises(ValueError):
            M.ModelConfig(ffn_act="gelu", quant_groups="linear")
        model = random_model("attention,head", ffn_act="gelu")
        ids, mask, _ = random_batch(1)
        with torch.no_grad():
            self.assertTrue(torch.isfinite(model(ids, mask, mode="int")).all())

    def test_fp32_modes_are_the_same_computation(self):
        model = random_model("none")
        ids, mask, _ = random_batch(2)
        with torch.no_grad():
            self.assertTrue(torch.equal(model(ids, mask, mode="fake"),
                                        model(ids, mask, mode="int")))

    def test_checkpoint_round_trip_and_partial_initialisation(self):
        ids, mask, _ = random_batch(3)
        full = random_model("all")
        float_model = random_model("none", seed=4)
        with tempfile.TemporaryDirectory() as tmp:
            M.save_checkpoint(Path(tmp) / "q.pt", full, {"task": "unit"})
            back = M.load_checkpoint(Path(tmp) / "q.pt")
            self.assertEqual(M.checkpoint_meta(Path(tmp) / "q.pt")["meta"], {"task": "unit"})
            with torch.no_grad():
                self.assertTrue(torch.equal(full(ids, mask, mode="int"),
                                            back(ids, mask, mode="int")))
            # a float checkpoint initialises a quantized model; its steps need calibration
            M.save_checkpoint(Path(tmp) / "f.pt", float_model)
            student = M.build_model(full.cfg, str(Path(tmp) / "f.pt"))
            self.assertFalse(student.all_steps_initialized())
            self.assertTrue(torch.equal(student.classifier.weight, float_model.classifier.weight))
            done = student.calibrate([(ids, mask)], only_uninitialized=True)
            self.assertEqual(len(done), 30)                  # all but the two fixed act_p steps
            self.assertTrue(student.all_steps_initialized())


class Capture(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = random_model("all")
        ids, _, _ = random_batch(7, batch=3, length=19)
        cls.sentences = [ids[0:1], ids[1:2, :11], ids[2:3, :5]]

    def test_records_are_valid_primitive_cases(self):
        hidden, heads, inter = 128, 2, 512
        for sentence in self.sentences:
            t = sentence.shape[1]
            logits, records = self.model.capture(sentence)
            self.assertEqual([r["name"] for r in records], EXPECTED_OPS)
            self.assertEqual(self.model.op_names(), EXPECTED_OPS)
            shapes = {"q_proj": (t, hidden, hidden), "k_proj": (t, hidden, hidden),
                      "v_proj": (t, hidden, hidden), "attn_scores": (t, hidden // heads, t),
                      "attn_context": (t, t, hidden // heads), "o_proj": (t, hidden, hidden),
                      "ffn1": (t, hidden, inter), "ffn2": (t, inter, hidden),
                      "pooler": (1, hidden, hidden), "classifier": (1, hidden, 2)}
            for r in records:
                positions, d_in, d_out = shapes[r["name"].split(".")[-1]]
                self.assertEqual(r["x_codes"].shape, (positions, d_in))
                self.assertEqual(r["w_codes"].shape, (d_out, d_in))
                self.assertEqual(r["const"].shape, (d_out,))
                self.assertEqual(r["y_int"].shape, (positions, d_out))
                self.assertEqual(r["float_ref"].shape, (positions, d_out))
                self.assertEqual(r["x_codes"].dtype, np.uint8)
                self.assertEqual(r["w_codes"].dtype, np.int8)
                self.assertEqual(r["const"].dtype, np.int64)
                self.assertEqual(r["y_int"].dtype, np.int64)
                self.assertEqual(r["float_ref"].dtype, np.float32)
                self.assertIsInstance(r["scale"], float)
                self.assertGreater(r["scale"], 0.0)
                self.assertEqual(r["relu"], r["name"].endswith("ffn1"))
                self.assertGreaterEqual(int(r["w_codes"].min()), -7)
                self.assertLessEqual(int(r["w_codes"].max()), 7)
                # make_case re-checks the ranges and y_int against primitive.matmul_ref
                case = P.make_case(r["name"], r["x_codes"], r["w_codes"], r["const"], r["relu"],
                                   y=r["y_int"], kind=r["kind"])
                self.assertEqual(case.positions, positions)
                error = np.abs(r["y_int"] * r["scale"] - r["float_ref"].astype(np.float64)).max()
                self.assertLess(error, OP_TOLERANCE, r["name"])
            self.assertEqual(records[-1]["kind"], "linear")
            self.assertEqual(records[3]["kind"], "attn_scores")
            self.assertEqual(records[5]["kind"], "attn_context")
            # the classifier record reproduces the logits
            last = records[-1]
            self.assertTrue(np.allclose(last["y_int"] * last["scale"], logits.numpy(), atol=1e-6))

    def test_constants_fold_bias_and_zero_point(self):
        _, records = self.model.capture(self.sentences[0])
        by_name = {r["name"]: r for r in records}
        model = self.model
        layer = model.bert.encoder.layer[0]
        # attention scores: only the zero-point correction of the signed Q codes
        r = by_name["L0.h1.attn_scores"]
        self.assertTrue(np.array_equal(r["const"], -8 * r["w_codes"].astype(np.int64).sum(axis=1)))
        # attention context: unsigned probabilities, no constant
        self.assertFalse(by_name["L0.h0.attn_context"]["const"].any())
        # ffn2: unsigned ReLU codes, the constant is the integer bias alone
        r = by_name["L0.ffn2"]
        grid = (layer.quant["act_ffn2"].step * layer.quant["w_ffn2"].step).detach()
        b_int = torch.round(layer.output.dense.bias / grid).detach().numpy().astype(np.int64)
        self.assertTrue(np.array_equal(r["const"], b_int))
        self.assertAlmostEqual(r["scale"], float(grid), places=12)
        # q_proj: integer bias minus 8 * row sum of the weight codes
        r = by_name["L0.q_proj"]
        grid = (layer.quant["act_in"].step * layer.quant["w_q"].step).detach()
        query = getattr(layer.attention, "self").query
        b_int = torch.round(query.bias / grid).detach().numpy().astype(np.int64)
        self.assertTrue(np.array_equal(r["const"],
                                       b_int - 8 * r["w_codes"].astype(np.int64).sum(axis=1)))
        # q, k and v projections share the input codes
        self.assertTrue(np.array_equal(by_name["L0.q_proj"]["x_codes"],
                                       by_name["L0.k_proj"]["x_codes"]))
        self.assertTrue(np.array_equal(by_name["L0.q_proj"]["x_codes"],
                                       by_name["L0.v_proj"]["x_codes"]))
        # ffn1 applies the ReLU inside the primitive
        self.assertGreaterEqual(int(by_name["L0.ffn1"]["y_int"].min()), 0)

    def test_capture_is_deterministic(self):
        _, first = self.model.capture(self.sentences[1])
        _, second = self.model.capture(self.sentences[1])
        for a, b in zip(first, second):
            self.assertEqual(a["name"], b["name"])
            self.assertEqual(a["scale"], b["scale"])
            for key in ("x_codes", "w_codes", "const", "y_int", "float_ref"):
                self.assertTrue(np.array_equal(a[key], b[key]))

    def test_capture_matches_the_plain_integer_forward(self):
        with torch.no_grad():
            plain = self.model(self.sentences[0], None, mode="int")
        logits, _ = self.model.capture(self.sentences[0])
        self.assertTrue(torch.equal(plain, logits))

    def test_capture_rejects_batches_padding_and_fake_mode(self):
        ids, mask, _ = random_batch(8)
        with self.assertRaises(ValueError):
            self.model(ids, None, mode="int", recorder=M.Recorder())
        with self.assertRaises(ValueError):
            self.model(ids[1:2], mask[1:2], mode="int", recorder=M.Recorder())
        with self.assertRaises(ValueError):
            self.model(ids[:1], None, mode="fake", recorder=M.Recorder())

    def test_partial_groups_record_only_their_ops(self):
        sentence = self.sentences[1]
        for groups, count in (("linear", 12), ("attention", 8), ("head", 2),
                              ("linear,attention", 20)):
            model = random_model(groups)
            _, records = model.capture(sentence)
            self.assertEqual(len(records), count)
            self.assertEqual([r["name"] for r in records], model.op_names())
            for r in records:
                P.make_case(r["name"], r["x_codes"], r["w_codes"], r["const"], r["relu"],
                            y=r["y_int"], kind=r["kind"])

    def test_float64_capture_is_exact_to_rounding(self):
        report = T.measure_op_error(self.model, _as_split(self.sentences), 3, torch.float64)
        self.assertLess(report["max_abs_error"], 1e-12)
        report = T.measure_op_error(self.model, _as_split(self.sentences), 3, torch.float32)
        self.assertEqual(report["primitive_cases_checked"], 3 * 22)
        self.assertTrue(report["meets_target"])


def _as_split(sentences):
    from nlpmap import data as D

    width = max(s.shape[1] for s in sentences)
    ids = torch.zeros((len(sentences), width), dtype=torch.long)
    for row, s in enumerate(sentences):
        ids[row, :s.shape[1]] = s[0]
    lengths = torch.tensor([s.shape[1] for s in sentences])
    return D.Split(ids, lengths, torch.zeros(len(sentences), dtype=torch.long))


class Modes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.model = random_model("all", n_classes=4, seed=3)
        cls.ids, cls.mask, cls.lengths = random_batch(11, batch=8, length=24)

    def test_fake_and_integer_logits_agree(self):
        with torch.no_grad():
            fake = self.model(self.ids, self.mask, mode="fake")
            integer = self.model(self.ids, self.mask, mode="int")
        self.assertEqual(tuple(fake.shape), (8, 4))
        self.assertLess(float((fake - integer).abs().max()), 1e-4)
        self.assertTrue(torch.equal(fake.argmax(dim=-1), integer.argmax(dim=-1)))

    def test_padded_batch_equals_unpadded_sentences(self):
        for mode in ("fake", "int"):
            with torch.no_grad():
                batch = self.model(self.ids, self.mask, mode=mode)
                for row in range(self.ids.shape[0]):
                    n = int(self.lengths[row])
                    single = self.model(self.ids[row:row + 1, :n], None, mode=mode)
                    self.assertLess(float((single[0] - batch[row]).abs().max()), 1e-4,
                                    "mode %s row %d" % (mode, row))

    def test_more_padding_does_not_change_the_result(self):
        extra = torch.zeros((self.ids.shape[0], 9), dtype=torch.long)
        ids = torch.cat([self.ids, extra], dim=1)
        mask = torch.cat([self.mask, extra], dim=1)
        for mode in ("fake", "int"):
            with torch.no_grad():
                a = self.model(self.ids, self.mask, mode=mode)
                b = self.model(ids, mask, mode=mode)
            self.assertLess(float((a - b).abs().max()), 1e-4)

    def test_training_step_updates_weights_and_steps(self):
        model = random_model("all", seed=5)
        model.train()
        ids, mask, _ = random_batch(12)
        labels = torch.tensor([0, 1, 0, 1, 1, 0])
        optimizer = T.make_optimizer(model, 1e-3, 1e-2, 0.01)
        before = {name: value.clone() for name, value in model.named_parameters()}
        logits, aux = model(ids, mask, mode="fake", return_aux=True)
        self.assertEqual(len(aux["hidden"]), 2)
        self.assertEqual(tuple(aux["attn_scores"][0].shape), (6, 2, 24, 24))
        loss = torch.nn.functional.cross_entropy(logits, labels)
        loss = loss + T.hidden_distillation(aux["hidden"], [h.detach() + 0.1 for h in aux["hidden"]],
                                            mask)
        loss = loss + T.attention_distillation(
            aux["attn_scores"], [s.detach() * 0.5 for s in aux["attn_scores"]], mask)
        loss = loss + T.logit_distillation(logits, logits.detach() * 2.0, 2.0)
        self.assertTrue(torch.isfinite(loss))
        loss.backward()
        for name, param in model.named_parameters():
            if "position_embeddings" in name or "token_type" in name:
                continue
            self.assertIsNotNone(param.grad, name)
            self.assertTrue(torch.isfinite(param.grad).all(), name)
        optimizer.step()
        changed = [name for name, value in model.named_parameters()
                   if not torch.equal(value, before[name])]
        self.assertIn("bert.encoder.layer.0.quant.act_in.log_step", changed)
        self.assertIn("bert.encoder.layer.1.quant.act_p.log_step", changed)
        self.assertIn("bert.encoder.layer.0.quant.dyn_k.log_step", changed)
        self.assertIn("head_quant.w_cls.log_step", changed)
        self.assertIn("bert.encoder.layer.0.intermediate.dense.weight", changed)

    def test_evaluate_modes_counts(self):
        from nlpmap import data as D

        split = D.Split(self.ids, self.lengths, torch.tensor([0, 1, 2, 3, 0, 1, 2, 3]))
        result = T.evaluate_modes(self.model, split, batch_size=3)
        self.assertEqual(result["n"], 8)
        self.assertEqual(result["pred_diff"], 0)
        self.assertEqual(result["acc_fake"], result["acc_int"])


if __name__ == "__main__":
    unittest.main()
