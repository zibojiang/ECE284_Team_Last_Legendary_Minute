"""W4A4 BERT-tiny whose matrix products are calls of the hardware primitive.

The module tree and the parameter names follow the Hugging Face BERT layout
(bert.embeddings..., bert.encoder.layer.N..., bert.pooler.dense, classifier),
so the pretrained checkpoint google/bert_uncased_L-2_H-128_A-2 loads directly.
Quantizers live next to the layers they serve (bert.encoder.layer.N.quant.*,
head_quant.*) and exist only for the quantization groups that are switched on:

    "linear"     q/k/v/o projections and both FFN layers
    "attention"  attn_scores (Q x K^T) and attn_context (P x V)
    "head"       pooler and classifier

Two forward modes run over the same parameters:

    mode "fake"  ordinary fake-quantised float computation (training, reference)
    mode "int"   every quantized op builds its integer operands and computes
                 y_int with quant.int_matmul (identical to primitive.matmul_ref),
                 then multiplies by the float scale of the op

Op names (fixed; they are the names of the hardware op cases):

    L{l}.q_proj  L{l}.k_proj  L{l}.v_proj
    L{l}.h{h}.attn_scores  L{l}.h{h}.attn_context
    L{l}.o_proj  L{l}.ffn1  L{l}.ffn2
    pooler  classifier
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, Iterator, List, Optional, Tuple

import numpy as np
import torch
import torch.nn.functional as F
from torch import nn

from . import quant as Q

PRETRAINED_NAME = "google/bert_uncased_L-2_H-128_A-2"
GROUPS = ("linear", "attention", "head")
MASK_VALUE = -1.0e4            # added to the scores of padded keys before softmax


def parse_groups(text: Any) -> Tuple[str, ...]:
    """Normalise a group selection ("linear,attention", "all", "none", a list)."""
    if isinstance(text, str):
        text = text.strip().lower()
        if text in ("", "none", "fp32"):
            items: List[str] = []
        elif text == "all":
            items = list(GROUPS)
        else:
            items = [part.strip() for part in text.replace("+", ",").split(",") if part.strip()]
    else:
        items = [str(part) for part in (text or [])]
    for item in items:
        if item not in GROUPS:
            raise ValueError("unknown quantization group %r (choose from %s)" % (item, GROUPS))
    return tuple(g for g in GROUPS if g in items)


@dataclass
class ModelConfig:
    n_classes: int = 2
    vocab_size: int = 30522
    hidden: int = 128
    n_layers: int = 2
    n_heads: int = 2
    intermediate: int = 512
    max_position: int = 512
    type_vocab: int = 2
    layer_norm_eps: float = 1e-12
    dropout: float = 0.1
    ffn_act: str = "relu"                       # "relu" or "gelu" (gelu: FP32 linear group only)
    quant_groups: Tuple[str, ...] = ()
    bits: int = 4

    def __post_init__(self):
        self.quant_groups = parse_groups(self.quant_groups)
        if self.ffn_act not in ("relu", "gelu"):
            raise ValueError("ffn_act must be 'relu' or 'gelu'")
        if self.ffn_act == "gelu" and "linear" in self.quant_groups:
            raise ValueError("the quantized FFN needs ReLU (the SFU of the core computes ReLU only)")
        if self.hidden % self.n_heads != 0:
            raise ValueError("hidden must be a multiple of n_heads")

    def to_dict(self) -> Dict[str, Any]:
        data = asdict(self)
        data["quant_groups"] = list(self.quant_groups)
        return data

    @staticmethod
    def from_dict(data: Dict[str, Any]) -> "ModelConfig":
        return ModelConfig(**data)


# ---------------------------------------------------------------------------
# Containers with the Hugging Face parameter names
# ---------------------------------------------------------------------------
class Embeddings(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.word_embeddings = nn.Embedding(cfg.vocab_size, cfg.hidden, padding_idx=0)
        self.position_embeddings = nn.Embedding(cfg.max_position, cfg.hidden)
        self.token_type_embeddings = nn.Embedding(cfg.type_vocab, cfg.hidden)
        self.LayerNorm = nn.LayerNorm(cfg.hidden, eps=cfg.layer_norm_eps)


class SelfAttention(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.query = nn.Linear(cfg.hidden, cfg.hidden)
        self.key = nn.Linear(cfg.hidden, cfg.hidden)
        self.value = nn.Linear(cfg.hidden, cfg.hidden)


class DenseNorm(nn.Module):
    """dense followed (after the residual add) by LayerNorm."""

    def __init__(self, d_in: int, d_out: int, eps: float):
        super().__init__()
        self.dense = nn.Linear(d_in, d_out)
        self.LayerNorm = nn.LayerNorm(d_out, eps=eps)


class Dense(nn.Module):
    def __init__(self, d_in: int, d_out: int):
        super().__init__()
        self.dense = nn.Linear(d_in, d_out)


class Attention(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        setattr(self, "self", SelfAttention(cfg))
        self.output = DenseNorm(cfg.hidden, cfg.hidden, cfg.layer_norm_eps)


class EncoderLayer(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.attention = Attention(cfg)
        self.intermediate = Dense(cfg.hidden, cfg.intermediate)
        self.output = DenseNorm(cfg.intermediate, cfg.hidden, cfg.layer_norm_eps)
        quant: Dict[str, nn.Module] = {}
        if "linear" in cfg.quant_groups:
            quant["act_in"] = Q.ActQuant(True, cfg.bits)       # shared by q/k/v projections
            quant["w_q"] = Q.WeightQuant(cfg.bits)
            quant["w_k"] = Q.WeightQuant(cfg.bits)
            quant["w_v"] = Q.WeightQuant(cfg.bits)
            quant["act_ctx"] = Q.ActQuant(True, cfg.bits)      # input of o_proj
            quant["w_o"] = Q.WeightQuant(cfg.bits)
            quant["act_ffn1"] = Q.ActQuant(True, cfg.bits)
            quant["w_ffn1"] = Q.WeightQuant(cfg.bits)
            quant["act_ffn2"] = Q.ActQuant(False, cfg.bits)    # ReLU output, zero point 0
            quant["w_ffn2"] = Q.WeightQuant(cfg.bits)
        if "attention" in cfg.quant_groups:
            levels = (1 << cfg.bits) - 1
            quant["act_q"] = Q.ActQuant(True, cfg.bits)        # Q of both heads
            quant["dyn_k"] = Q.DynWeightQuant(cfg.bits)        # K of both heads (weight role)
            quant["act_p"] = Q.ActQuant(False, cfg.bits, init_step=1.0 / levels)
            quant["dyn_v"] = Q.DynWeightQuant(cfg.bits)        # V of both heads (weight role)
        self.quant = nn.ModuleDict(quant)


class Encoder(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.layer = nn.ModuleList([EncoderLayer(cfg) for _ in range(cfg.n_layers)])


class BertBody(nn.Module):
    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.embeddings = Embeddings(cfg)
        self.encoder = Encoder(cfg)
        self.pooler = Dense(cfg.hidden, cfg.hidden)


# ---------------------------------------------------------------------------
# Capture
# ---------------------------------------------------------------------------
class Recorder:
    """Collects one record (a dict) per primitive call, in execution order.

    Record keys: name, kind ("linear", "attn_scores" or "attn_context"),
    x_codes (uint8 [T, d_in]), w_codes (int8 [d_out, d_in]), const (int64
    [d_out]), relu (bool), y_int (int64 [T, d_out]), scale (float; y_int * scale
    is the float output of the op) and float_ref (float array [T, d_out]: what
    the fake-quantised float path computes from the same quantized operands).
    All arrays are numpy arrays.
    """

    def __init__(self):
        self.records: List[Dict[str, Any]] = []

    def __call__(self, record: Dict[str, Any]) -> None:
        self.records.append(record)

    def names(self) -> List[str]:
        return [r["name"] for r in self.records]


def _to_numpy_int(t: torch.Tensor, dtype) -> np.ndarray:
    return t.detach().cpu().numpy().astype(dtype)


class _State:
    """Per-call settings handed to the op helpers."""

    def __init__(self, mode: str, token_mask: torch.Tensor, recorder, calibrating: bool,
                 override=None):
        self.mode = mode
        self.token_mask = token_mask            # bool [B, T], True for real tokens
        self.recorder = recorder
        self.calibrating = calibrating
        self.override = override

    def replace(self, name: str, y_int: torch.Tensor) -> torch.Tensor:
        """Integer result of op `name`, or what the override callable returns for it."""
        if self.override is None:
            return y_int
        flat = y_int.reshape(-1, y_int.shape[-1])               # [T, d_out]
        new = self.override(name, flat)
        if new is None:
            return y_int
        new = torch.as_tensor(new, dtype=y_int.dtype, device=y_int.device)
        if new.shape != flat.shape:
            raise ValueError("override of %s has shape %s, expected %s"
                             % (name, tuple(new.shape), tuple(flat.shape)))
        return new.reshape(y_int.shape)

    def record(self, name, kind, x_codes, w_codes, const, relu, y_int, scale, float_ref):
        d_in = x_codes.shape[-1]
        d_out = w_codes.shape[-2]
        self.recorder({
            "name": name,
            "kind": kind,
            "x_codes": _to_numpy_int(x_codes.reshape(-1, d_in), np.uint8),
            "w_codes": _to_numpy_int(w_codes.reshape(d_out, d_in), np.int8),
            "const": _to_numpy_int(const.reshape(d_out), np.int64),
            "relu": bool(relu),
            "y_int": _to_numpy_int(y_int.reshape(-1, d_out), np.int64),
            "scale": float(scale),
            "float_ref": float_ref.detach().cpu().reshape(-1, d_out).numpy().copy(),
        })


# ---------------------------------------------------------------------------
# The model
# ---------------------------------------------------------------------------
class QBertTiny(nn.Module):
    """BERT-tiny classifier with switchable W4A4 quantization groups."""

    def __init__(self, cfg: ModelConfig):
        super().__init__()
        self.cfg = cfg
        self.bert = BertBody(cfg)
        self.dropout = nn.Dropout(cfg.dropout)
        self.classifier = nn.Linear(cfg.hidden, cfg.n_classes)
        head: Dict[str, nn.Module] = {}
        if "head" in cfg.quant_groups:
            head["act_pool"] = Q.ActQuant(True, cfg.bits)
            head["w_pool"] = Q.WeightQuant(cfg.bits)
            head["act_cls"] = Q.ActQuant(True, cfg.bits)
            head["w_cls"] = Q.WeightQuant(cfg.bits)
        self.head_quant = nn.ModuleDict(head)
        self._calibrating = False
        self.apply(self._init_weights)

    @staticmethod
    def _init_weights(module: nn.Module) -> None:
        if isinstance(module, (nn.Linear, nn.Embedding)):
            nn.init.normal_(module.weight, mean=0.0, std=0.02)
            if isinstance(module, nn.Linear):
                nn.init.zeros_(module.bias)
            elif module.padding_idx is not None:
                with torch.no_grad():
                    module.weight[module.padding_idx].zero_()
        elif isinstance(module, nn.LayerNorm):
            nn.init.ones_(module.weight)
            nn.init.zeros_(module.bias)

    # -- bookkeeping ----------------------------------------------------
    def named_quantizers(self) -> Iterator[Tuple[str, Q.LsqQuantizer]]:
        """(name, quantizer) pairs, e.g. ("L0.act_in", ...), ("head.w_cls", ...)."""
        for index, layer in enumerate(self.bert.encoder.layer):
            for key, module in layer.quant.items():
                yield "L%d.%s" % (index, key), module
        for key, module in self.head_quant.items():
            yield "head.%s" % key, module

    def weight_quantizer_pairs(self) -> List[Tuple[str, nn.Linear, Q.WeightQuant]]:
        """(name, linear layer, its weight quantizer) for every quantized linear op."""
        pairs = []
        for index, layer in enumerate(self.bert.encoder.layer):
            if "w_q" in layer.quant:
                att = getattr(layer.attention, "self")
                for key, lin in (("w_q", att.query), ("w_k", att.key), ("w_v", att.value),
                                 ("w_o", layer.attention.output.dense),
                                 ("w_ffn1", layer.intermediate.dense),
                                 ("w_ffn2", layer.output.dense)):
                    pairs.append(("L%d.%s" % (index, key), lin, layer.quant[key]))
        if "w_pool" in self.head_quant:
            pairs.append(("head.w_pool", self.bert.pooler.dense, self.head_quant["w_pool"]))
            pairs.append(("head.w_cls", self.classifier, self.head_quant["w_cls"]))
        return pairs

    def step_sizes(self) -> Dict[str, float]:
        return {name: quantizer.step_value() for name, quantizer in self.named_quantizers()}

    def quantizer_parameters(self) -> List[nn.Parameter]:
        return [quantizer.log_step for _, quantizer in self.named_quantizers()]

    def op_names(self) -> List[str]:
        """Names of the quantized ops in execution order (the capture order)."""
        groups = self.cfg.quant_groups
        names: List[str] = []
        for index in range(self.cfg.n_layers):
            prefix = "L%d." % index
            if "linear" in groups:
                names += [prefix + "q_proj", prefix + "k_proj", prefix + "v_proj"]
            if "attention" in groups:
                names += [prefix + "h%d.attn_scores" % h for h in range(self.cfg.n_heads)]
                names += [prefix + "h%d.attn_context" % h for h in range(self.cfg.n_heads)]
            if "linear" in groups:
                names += [prefix + "o_proj", prefix + "ffn1", prefix + "ffn2"]
        if "head" in groups:
            names += ["pooler", "classifier"]
        return names

    # -- calibration ----------------------------------------------------
    @torch.no_grad()
    def calibrate(self, batches: Iterable[Tuple[torch.Tensor, torch.Tensor]],
                  only_uninitialized: bool = False, seed: int = 0) -> Dict[str, float]:
        """Initialise the step sizes from the float model.

        Weight steps minimise the quantization error of the weights. Activation
        steps (ActQuant, DynWeightQuant) minimise the error of the activations
        observed while `batches` (pairs of input_ids, attention_mask) run through
        the model with all quantizers bypassed. Quantizers built with a fixed
        initial step (the attention probabilities, 1 / 15) keep it. Returns the
        steps that were set.
        """
        was_training = self.training
        self.eval()
        weight_quantizers = {id(wq) for _, _, wq in self.weight_quantizer_pairs()}
        done: Dict[str, float] = {}
        for name, lin, wq in self.weight_quantizer_pairs():
            if only_uninitialized and bool(wq.initialized):
                continue
            done[name] = wq.init_from(lin.weight)
        observed = []
        for index, (name, quantizer) in enumerate(self.named_quantizers()):
            if id(quantizer) in weight_quantizers or quantizer.fixed_init:
                continue
            if only_uninitialized and bool(quantizer.initialized):
                continue
            quantizer.start_observing(seed + index)
            observed.append((name, quantizer))
        if observed:
            self._calibrating = True
            try:
                for input_ids, attention_mask in batches:
                    self.forward(input_ids, attention_mask)
            finally:
                self._calibrating = False
            for name, quantizer in observed:
                done[name] = quantizer.finish_observing()
        self.train(was_training)
        return done

    def all_steps_initialized(self) -> bool:
        return all(bool(quantizer.initialized) for _, quantizer in self.named_quantizers())

    # -- quantized ops --------------------------------------------------
    @staticmethod
    def _fake_linear(x, lin, aq, wq, relu):
        grid = aq.step * wq.step
        y = F.linear(aq(x), wq(lin.weight), Q.bias_fake(lin.bias, grid))
        return torch.relu(y) if relu else y

    def _linear(self, st: _State, name: str, x: torch.Tensor, lin: nn.Linear, quant,
                act_key: str, w_key: str, relu: bool = False, masked: bool = True):
        """One linear op: float, fake-quantised or integer (one primitive call)."""
        if act_key not in quant:
            y = lin(x)
            return torch.relu(y) if relu else y
        aq, wq = quant[act_key], quant[w_key]
        if st.calibrating:
            aq.observe(x, st.token_mask.unsqueeze(-1) if masked else None)
            y = lin(x)
            return torch.relu(y) if relu else y
        if st.mode == "fake":
            return self._fake_linear(x, lin, aq, wq, relu)
        x_codes = aq.hw_codes(x)                              # 0 .. 15
        w_codes = wq.int_codes(lin.weight)                    # -7 .. 7
        grid = aq.step * wq.step
        const = Q.bias_int(lin.bias, grid) - aq.zero_point * w_codes.sum(dim=1)
        y_int = st.replace(name, Q.int_matmul(x_codes, w_codes, const, relu))
        y = (y_int * grid.double()).to(x.dtype)
        if st.recorder is not None:
            ref = self._fake_linear(x, lin, aq, wq, relu)
            st.record(name, "linear", x_codes, w_codes, const, relu, y_int, float(grid), ref)
        return y

    def _split_heads(self, x: torch.Tensor) -> torch.Tensor:
        b, t, _ = x.shape
        return x.view(b, t, self.cfg.n_heads, -1).transpose(1, 2)        # [B, H, T, dh]

    def _replace_heads(self, st: _State, prefix: str, kind: str, y_int: torch.Tensor):
        """Apply the override of st to the per-head results [1, H, T, d_out]."""
        if st.override is None:
            return y_int
        heads = [st.replace("%sh%d.%s" % (prefix, h, kind), y_int[0, h])
                 for h in range(self.cfg.n_heads)]
        return torch.stack(heads).unsqueeze(0)

    def _attention(self, st: _State, prefix: str, quant, q, k, v, key_bias):
        """Scores, softmax and context of all heads. Returns (context, scores)."""
        qh, kh, vh = self._split_heads(q), self._split_heads(k), self._split_heads(v)
        head_size = qh.shape[-1]
        inv_sqrt = 1.0 / math.sqrt(head_size)
        quantized = "act_q" in quant and not st.calibrating
        if "act_q" in quant and st.calibrating:
            mask = st.token_mask[:, None, :, None]
            quant["act_q"].observe(qh, mask)
            quant["dyn_k"].observe(kh, mask)
            quant["dyn_v"].observe(vh, mask)

        # attn_scores: x = codes of Q_h [T, dh], w = codes of K_h [T_keys, dh]
        if not quantized:
            scores = torch.matmul(qh, kh.transpose(-1, -2)) * inv_sqrt
        elif st.mode == "fake":
            aq, dk = quant["act_q"], quant["dyn_k"]
            scores = torch.matmul(aq(qh), dk(kh).transpose(-1, -2)) * inv_sqrt
        else:
            aq, dk = quant["act_q"], quant["dyn_k"]
            x_codes = aq.hw_codes(qh)                                    # [B, H, T, dh]
            w_codes = dk.int_codes(kh)                                   # [B, H, Tk, dh]
            const = -aq.zero_point * w_codes.sum(dim=-1)                 # [B, H, Tk]
            y_int = Q.int_matmul(x_codes, w_codes, const)                # [B, H, T, Tk]
            y_int = self._replace_heads(st, prefix, "attn_scores", y_int)
            grid = aq.step * dk.step * inv_sqrt
            scores = (y_int * grid.double()).to(q.dtype)
            if st.recorder is not None:
                ref = torch.matmul(aq(qh), dk(kh).transpose(-1, -2)) * inv_sqrt
                for h in range(self.cfg.n_heads):
                    st.record("%sh%d.attn_scores" % (prefix, h), "attn_scores",
                              x_codes[0, h], w_codes[0, h], const[0, h], False,
                              y_int[0, h], float(grid), ref[0, h])

        scores = scores + key_bias                                       # mask padded keys
        probs = torch.softmax(scores, dim=-1)

        # attn_context: x = codes of P_h [T, T_keys], w[j][u] = code of V_h[u][j]
        if not quantized:
            if "act_q" not in quant:
                probs = self.dropout(probs)
            context = torch.matmul(probs, vh)
        elif st.mode == "fake":
            context = torch.matmul(quant["act_p"](probs), quant["dyn_v"](vh))
        else:
            ap, dv = quant["act_p"], quant["dyn_v"]
            x_codes = ap.hw_codes(probs)                                 # [B, H, T, Tk]
            w_codes = dv.int_codes(vh).transpose(-1, -2)                 # [B, H, dh, Tk]
            const = torch.zeros(w_codes.shape[:-1], dtype=w_codes.dtype, device=w_codes.device)
            y_int = Q.int_matmul(x_codes, w_codes, const)                # [B, H, T, dh]
            y_int = self._replace_heads(st, prefix, "attn_context", y_int)
            grid = ap.step * dv.step
            context = (y_int * grid.double()).to(q.dtype)
            if st.recorder is not None:
                ref = torch.matmul(ap(probs), dv(vh))
                for h in range(self.cfg.n_heads):
                    st.record("%sh%d.attn_context" % (prefix, h), "attn_context",
                              x_codes[0, h], w_codes[0, h], const[0, h], False,
                              y_int[0, h], float(grid), ref[0, h])

        b, _, t, _ = context.shape
        context = context.transpose(1, 2).reshape(b, t, -1)             # merge the heads
        return context, scores

    # -- forward --------------------------------------------------------
    def forward(self, input_ids: torch.Tensor, attention_mask: Optional[torch.Tensor] = None,
                mode: str = "fake", recorder=None, return_aux: bool = False,
                override=None):
        """Logits [B, n_classes]; with return_aux also a dict of intermediate values.

        input_ids [B, T]; attention_mask [B, T] with 1 for real tokens (None: no
        padding). mode is "fake" or "int". A recorder (see Recorder) needs mode
        "int" and one unpadded sentence. aux["hidden"] holds the output of every
        encoder layer and aux["attn_scores"] the masked attention scores
        [B, H, T, T] of every layer (for distillation).

        override (optional, mode "int", one unpadded sentence): a callable
        override(name, y_int) -> tensor/array or None that is called once per
        primitive op with its integer result ([T, d_out]; int64). A returned
        value of the same shape REPLACES the result before it is scaled and
        used downstream (and before it is recorded); None keeps it. This is how
        results of the RTL simulation are fed back (scripts/replay_from_rtl.py).
        The default None leaves the computation untouched.
        """
        if mode not in ("fake", "int"):
            raise ValueError("mode must be 'fake' or 'int'")
        if input_ids.dim() != 2:
            raise ValueError("input_ids must have shape [B, T]")
        if attention_mask is None:
            token_mask = torch.ones_like(input_ids, dtype=torch.bool)
        else:
            token_mask = attention_mask.to(torch.bool)
        if recorder is not None:
            if mode != "int":
                raise ValueError("capture needs mode 'int'")
            if input_ids.shape[0] != 1 or not bool(token_mask.all()):
                raise ValueError("capture needs a single unpadded sentence")
        if override is not None:
            if mode != "int":
                raise ValueError("override needs mode 'int'")
            if input_ids.shape[0] != 1 or not bool(token_mask.all()):
                raise ValueError("override needs a single unpadded sentence")
        if self._calibrating:
            recorder = None
        st = _State(mode, token_mask, recorder, self._calibrating, override)

        emb = self.bert.embeddings
        t = input_ids.shape[1]
        positions = torch.arange(t, device=input_ids.device)
        x = (emb.word_embeddings(input_ids) + emb.position_embeddings(positions)[None, :, :]
             + emb.token_type_embeddings.weight[0][None, None, :])
        x = self.dropout(emb.LayerNorm(x))
        key_bias = torch.zeros(token_mask.shape, dtype=x.dtype, device=x.device)
        key_bias = key_bias.masked_fill(~token_mask, MASK_VALUE)[:, None, None, :]

        hidden, attn_scores = [], []
        for index, layer in enumerate(self.bert.encoder.layer):
            prefix = "L%d." % index
            quant = layer.quant
            att = getattr(layer.attention, "self")
            q = self._linear(st, prefix + "q_proj", x, att.query, quant, "act_in", "w_q")
            k = self._linear(st, prefix + "k_proj", x, att.key, quant, "act_in", "w_k")
            v = self._linear(st, prefix + "v_proj", x, att.value, quant, "act_in", "w_v")
            context, scores = self._attention(st, prefix, quant, q, k, v, key_bias)
            o = self._linear(st, prefix + "o_proj", context, layer.attention.output.dense,
                             quant, "act_ctx", "w_o")
            x1 = layer.attention.output.LayerNorm(self.dropout(o) + x)
            if "act_ffn1" in quant:
                h = self._linear(st, prefix + "ffn1", x1, layer.intermediate.dense, quant,
                                 "act_ffn1", "w_ffn1", relu=True)
            else:
                h = layer.intermediate.dense(x1)
                h = torch.relu(h) if self.cfg.ffn_act == "relu" else F.gelu(h)
            f = self._linear(st, prefix + "ffn2", h, layer.output.dense, quant,
                             "act_ffn2", "w_ffn2")
            x = layer.output.LayerNorm(self.dropout(f) + x1)
            hidden.append(x)
            attn_scores.append(scores)

        first = x[:, 0]
        pooled = torch.tanh(self._linear(st, "pooler", first, self.bert.pooler.dense,
                                         self.head_quant, "act_pool", "w_pool", masked=False))
        logits = self._linear(st, "classifier", self.dropout(pooled), self.classifier,
                              self.head_quant, "act_cls", "w_cls", masked=False)
        if return_aux:
            return logits, {"hidden": hidden, "attn_scores": attn_scores}
        return logits

    @torch.no_grad()
    def capture(self, input_ids: torch.Tensor,
                override=None) -> Tuple[torch.Tensor, List[Dict[str, Any]]]:
        """Integer-mode forward of one unpadded sentence [1, T]; (logits, records).

        override: see forward(); the records then hold the replaced results.
        """
        recorder = Recorder()
        was_training = self.training
        self.eval()
        logits = self.forward(input_ids, None, mode="int", recorder=recorder,
                              override=override)
        self.train(was_training)
        return logits, recorder.records


# ---------------------------------------------------------------------------
# Construction and checkpoints
# ---------------------------------------------------------------------------
def load_pretrained_body(model: QBertTiny, name: str = PRETRAINED_NAME) -> None:
    """Copy the pretrained encoder (embeddings, layers, pooler) into the model.

    Needs the checkpoint in the local Hugging Face cache; nothing is downloaded
    when HF_HUB_OFFLINE=1. The classifier keeps its random initialisation.
    """
    from transformers import BertModel
    from transformers.utils import logging as hf_logging

    hf_logging.set_verbosity_error()
    hf_logging.disable_progress_bar()
    source = BertModel.from_pretrained(name).state_dict()
    own = model.bert.state_dict()
    wanted = [key for key in own if ".quant." not in key]
    missing = [key for key in wanted if key not in source]
    if missing:
        raise RuntimeError("pretrained checkpoint lacks %s" % missing)
    for key in wanted:
        if own[key].shape != source[key].shape:
            raise RuntimeError("shape mismatch for %s" % key)
    model.bert.load_state_dict({key: source[key] for key in wanted}, strict=False)


def build_model(cfg: ModelConfig, init: str = "pretrained") -> QBertTiny:
    """New model. init: "pretrained", "random" or the path of a checkpoint.

    A checkpoint may come from a run with other quantization groups (for
    example the FP32 teacher): its parameters are copied, quantizers that the
    checkpoint does not have stay uninitialised (model.all_steps_initialized()
    is then False and model.calibrate() must run before quantized use).
    """
    model = QBertTiny(cfg)
    if init == "pretrained":
        load_pretrained_body(model)
    elif init != "random":
        payload = torch.load(init, map_location="cpu", weights_only=True)
        state = payload["state_dict"]
        own = model.state_dict()
        usable = {key: value for key, value in state.items() if key in own}
        skipped = [key for key in state if key not in own]
        bad = [key for key in skipped if ".quant." not in key and "head_quant." not in key]
        if bad:
            raise RuntimeError("checkpoint has parameters the model lacks: %s" % bad)
        result = model.load_state_dict(usable, strict=False)
        bad = [key for key in result.missing_keys
               if ".quant." not in key and "head_quant." not in key]
        if bad:
            raise RuntimeError("checkpoint lacks parameters: %s" % bad)
    return model


def save_checkpoint(path: Any, model: QBertTiny, meta: Optional[Dict[str, Any]] = None) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    torch.save({"config": model.cfg.to_dict(),
                "state_dict": {k: v.detach().cpu() for k, v in model.state_dict().items()},
                "meta": dict(meta or {})}, str(path))


def load_checkpoint(path: Any, device: Any = "cpu") -> QBertTiny:
    """Rebuild the model of a checkpoint exactly (config and all parameters); eval mode."""
    payload = torch.load(str(path), map_location="cpu", weights_only=True)
    model = QBertTiny(ModelConfig.from_dict(payload["config"]))
    model.load_state_dict(payload["state_dict"], strict=True)
    model.to(device)
    model.eval()
    return model


def checkpoint_meta(path: Any) -> Dict[str, Any]:
    payload = torch.load(str(path), map_location="cpu", weights_only=True)
    return {"config": payload["config"], "meta": payload.get("meta", {})}
