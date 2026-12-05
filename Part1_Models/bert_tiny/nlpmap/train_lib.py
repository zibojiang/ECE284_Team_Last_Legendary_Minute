"""Training, evaluation and integer-versus-float checks of the quantized BERT-tiny."""

from __future__ import annotations

import copy
import json
import math
import random
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import numpy as np
import torch
import torch.nn.functional as F

from . import data as D
from . import model as M
from . import primitive as P

OP_ERROR_TARGET = 1e-5         # criterion of Part 1: |integer path - float path| per op


def set_seed(seed: int) -> None:
    random.seed(seed)
    np.random.seed(seed)
    torch.manual_seed(seed)
    torch.cuda.manual_seed_all(seed)


def write_json(path: Any, payload: Any) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8", newline="\n") as handle:
        json.dump(payload, handle, indent=2, sort_keys=True)
        handle.write("\n")


# ---------------------------------------------------------------------------
# Evaluation
# ---------------------------------------------------------------------------
@torch.no_grad()
def predict(model: M.QBertTiny, split: D.Split, mode: str, batch_size: int = 256) -> torch.Tensor:
    """Logits [N, n_classes] of a split (model in eval mode, split on the model device)."""
    model.eval()
    out = []
    for input_ids, mask, _ in D.batches(split, batch_size):
        out.append(model(input_ids, mask, mode=mode))
    return torch.cat(out)


@torch.no_grad()
def evaluate_modes(model: M.QBertTiny, split: D.Split, batch_size: int = 256) -> Dict[str, Any]:
    """Accuracy of a split in fake and in integer mode, and how often they differ."""
    logits_fake = predict(model, split, "fake", batch_size)
    logits_int = predict(model, split, "int", batch_size)
    pred_fake = logits_fake.argmax(dim=-1)
    pred_int = logits_int.argmax(dim=-1)
    labels = split.labels
    return {
        "n": len(split),
        "acc_fake": float((pred_fake == labels).float().mean()),
        "acc_int": float((pred_int == labels).float().mean()),
        "correct_fake": int((pred_fake == labels).sum()),
        "correct_int": int((pred_int == labels).sum()),
        "pred_diff": int((pred_fake != pred_int).sum()),
        "max_logit_diff": float((logits_fake - logits_int).abs().max()),
    }


@torch.no_grad()
def measure_op_error(model: M.QBertTiny, split: D.Split, n_sentences: int = 100,
                     dtype: torch.dtype = torch.float32, check_cases: bool = True
                     ) -> Dict[str, Any]:
    """Compare the integer path with the float path, op by op, on the CPU.

    The first n_sentences of the split run one by one, unpadded, through the
    capture of a CPU copy of the model in the given dtype. For every op the
    maximum of |scale * y_int - float_ref| is collected, and (4-bit models,
    check_cases) every record is passed through primitive.make_case, which
    re-checks the code ranges and y_int against primitive.matmul_ref.
    """
    cpu_model = copy.deepcopy(model).to("cpu").to(dtype)
    cpu_model.eval()
    names = cpu_model.op_names()
    worst = {name: 0.0 for name in names}
    peak = {name: 0.0 for name in names}
    n = min(int(n_sentences), len(split))
    cases = 0
    check = check_cases and cpu_model.cfg.bits == 4
    ids_cpu, lengths_cpu = split.input_ids.cpu(), split.lengths.cpu()
    for i in range(n):
        sentence = ids_cpu[i:i + 1, :int(lengths_cpu[i])]
        _, records = cpu_model.capture(sentence)
        if [r["name"] for r in records] != names:
            raise RuntimeError("capture returned unexpected op names")
        for r in records:
            value = r["y_int"].astype(np.float64) * r["scale"]
            err = float(np.abs(value - r["float_ref"].astype(np.float64)).max())
            worst[r["name"]] = max(worst[r["name"]], err)
            peak[r["name"]] = max(peak[r["name"]], float(np.abs(value).max()))
            if check:
                P.make_case(r["name"], r["x_codes"], r["w_codes"], r["const"], r["relu"],
                            y=r["y_int"], kind=r["kind"])
                cases += 1
    overall = max(worst.values()) if worst else 0.0
    return {
        "dtype": str(dtype).replace("torch.", ""),
        "sentences": n,
        "ops_per_sentence": len(names),
        "primitive_cases_checked": cases,
        "max_abs_error": overall,
        "target": OP_ERROR_TARGET,
        "meets_target": bool(overall < OP_ERROR_TARGET),
        "per_op_max_abs_error": worst,
        "per_op_max_abs_value": peak,
    }


def op_error_report(model: M.QBertTiny, split: D.Split, n_sentences: int) -> Dict[str, Any]:
    """float32 op error; adds the float64 diagnostic when the target is missed."""
    if not model.cfg.quant_groups:
        return {}
    report = {"float32": measure_op_error(model, split, n_sentences, torch.float32)}
    if not report["float32"]["meets_target"]:
        report["float64_diagnostic"] = measure_op_error(model, split, n_sentences, torch.float64,
                                                        check_cases=False)
    return report


def full_evaluation(model: M.QBertTiny, task: D.TaskData, device, op_error_sentences: int = 100,
                    batch_size: int = 256) -> Dict[str, Any]:
    """Both modes on every labelled evaluation split, step sizes and op errors."""
    model.to(device)
    result: Dict[str, Any] = {"task": task.name, "quant_groups": list(model.cfg.quant_groups)}
    for name, split in task.eval_splits().items():
        result[name] = evaluate_modes(model, split.to(device), batch_size)
    result["step_sizes"] = model.step_sizes()
    result["op_error"] = op_error_report(model, task.val, op_error_sentences)
    return result


# ---------------------------------------------------------------------------
# Losses
# ---------------------------------------------------------------------------
def logit_distillation(student: torch.Tensor, teacher: torch.Tensor, temperature: float):
    t = float(temperature)
    return F.kl_div(F.log_softmax(student / t, dim=-1), F.softmax(teacher / t, dim=-1),
                    reduction="batchmean") * (t * t)


def hidden_distillation(student: List[torch.Tensor], teacher: List[torch.Tensor],
                        mask: torch.Tensor) -> torch.Tensor:
    """Mean squared error of the encoder layer outputs over the real tokens."""
    weight = mask.to(student[0].dtype).unsqueeze(-1)
    total = student[0].new_zeros(())
    for s, t in zip(student, teacher):
        total = total + (((s - t) ** 2) * weight).sum() / (weight.sum() * s.shape[-1])
    return total / len(student)


def attention_distillation(student: List[torch.Tensor], teacher: List[torch.Tensor],
                           mask: torch.Tensor) -> torch.Tensor:
    """KL(teacher || student) of the attention distributions, mean over real queries."""
    weight = mask.to(student[0].dtype)[:, None, :]                 # [B, 1, T] queries
    total = student[0].new_zeros(())
    for s, t in zip(student, teacher):
        log_s = F.log_softmax(s, dim=-1)
        log_t = F.log_softmax(t, dim=-1)
        kl = (log_t.exp() * (log_t - log_s)).sum(dim=-1)           # [B, H, T]
        total = total + (kl * weight).sum() / (weight.sum() * s.shape[1])
    return total / len(student)


# ---------------------------------------------------------------------------
# Training
# ---------------------------------------------------------------------------
DEFAULTS: Dict[str, Any] = {
    "task": "sst2",
    "groups": "none",              # "none", "all" or a comma list of linear, attention, head
    "ffn_act": "relu",
    "bits": 4,
    "init": "pretrained",          # "pretrained" or the path of a checkpoint
    "teacher": "",                 # checkpoint of the distillation teacher ("" = none)
    "ce_weight": 1.0,              # weight of the cross entropy with the labels
    "kd_logit": 0.0,               # weight of the logit distillation
    "kd_temp": 1.0,
    "kd_hidden": 0.0,              # weight of the hidden-state distillation
    "kd_attn": 0.0,                # weight of the attention distillation
    "epochs": 4,
    "batch_size": 32,
    "lr": 1e-4,
    "step_lr": 1e-3,               # learning rate of the log step sizes
    "weight_decay": 0.01,
    "warmup_ratio": 0.1,
    "dropout": 0.1,
    "seed": 0,
    "max_length": D.DEFAULT_MAX_LENGTH,
    "calib_batches": 16,           # batches of batch_size used for the step calibration
    "eval_batch_size": 256,
    "op_error_sentences": 100,
    "device": "cuda",
    "out": "",
}


def make_optimizer(model: M.QBertTiny, lr: float, step_lr: float, weight_decay: float):
    steps = {id(p) for p in model.quantizer_parameters()}
    decay, no_decay = [], []
    for name, param in model.named_parameters():
        if id(param) in steps:
            continue
        if name.endswith("bias") or "LayerNorm" in name:
            no_decay.append(param)
        else:
            decay.append(param)
    groups = [{"params": decay, "lr": lr, "weight_decay": weight_decay},
              {"params": no_decay, "lr": lr, "weight_decay": 0.0}]
    if steps:
        groups.append({"params": model.quantizer_parameters(), "lr": step_lr, "weight_decay": 0.0})
    return torch.optim.AdamW(groups)


def lr_factor(step: int, total: int, warmup: int) -> float:
    """Linear warmup followed by linear decay to zero."""
    if step < warmup:
        return (step + 1) / max(warmup, 1)
    return max(0.0, (total - step) / max(total - warmup, 1))


def train_run(cfg: Dict[str, Any], log=print) -> Dict[str, Any]:
    """One FP32 fine-tuning or QAT run. Writes the run directory; returns final.json."""
    cfg = {**DEFAULTS, **cfg}
    if not cfg["out"]:
        raise ValueError("an output run directory is required")
    out = Path(cfg["out"])
    out.mkdir(parents=True, exist_ok=True)
    started = time.time()
    set_seed(int(cfg["seed"]))
    device = torch.device(cfg["device"] if torch.cuda.is_available() else "cpu")
    cfg["device"] = str(device)

    task = D.load_task(cfg["task"], int(cfg["max_length"]))
    train_split = task.train.to(device)
    val_split = task.val.to(device)

    model_cfg = M.ModelConfig(n_classes=task.n_classes, dropout=float(cfg["dropout"]),
                              ffn_act=cfg["ffn_act"], quant_groups=M.parse_groups(cfg["groups"]),
                              bits=int(cfg["bits"]))
    cfg["groups"] = list(model_cfg.quant_groups)
    model = M.build_model(model_cfg, cfg["init"]).to(device)
    write_json(out / "config.json", {"train": cfg, "model": model_cfg.to_dict()})

    generator = torch.Generator().manual_seed(int(cfg["seed"]))
    calibrated: Dict[str, float] = {}
    if model_cfg.quant_groups and not model.all_steps_initialized():
        calib = []
        for input_ids, mask, _ in D.batches(train_split, int(cfg["batch_size"]), True, generator):
            calib.append((input_ids, mask))
            if len(calib) >= int(cfg["calib_batches"]):
                break
        calibrated = model.calibrate(calib, only_uninitialized=True, seed=int(cfg["seed"]))
        log("calibrated %d step sizes on %d batches" % (len(calibrated), len(calib)))

    teacher = None
    use_aux = float(cfg["kd_hidden"]) > 0.0 or float(cfg["kd_attn"]) > 0.0
    if cfg["teacher"]:
        teacher = M.load_checkpoint(cfg["teacher"], device)
        for param in teacher.parameters():
            param.requires_grad_(False)
    elif float(cfg["kd_logit"]) > 0.0 or use_aux:
        raise ValueError("distillation weights need a teacher checkpoint")

    history: List[Dict[str, Any]] = []
    if model_cfg.quant_groups or cfg["init"] != "pretrained":
        start_eval = evaluate_modes(model, val_split, int(cfg["eval_batch_size"]))
        history.append({"epoch": 0, "val_acc_fake": start_eval["acc_fake"],
                        "val_acc_int": start_eval["acc_int"],
                        "val_pred_diff": start_eval["pred_diff"]})
        log("epoch 0 (before training): val fake %.4f int %.4f"
            % (start_eval["acc_fake"], start_eval["acc_int"]))

    optimizer = make_optimizer(model, float(cfg["lr"]), float(cfg["step_lr"]),
                               float(cfg["weight_decay"]))
    base_lrs = [group["lr"] for group in optimizer.param_groups]
    steps_per_epoch = math.ceil(len(train_split) / int(cfg["batch_size"]))
    total_steps = steps_per_epoch * int(cfg["epochs"])
    warmup_steps = int(float(cfg["warmup_ratio"]) * total_steps)

    best = {"epoch": -1, "val_acc_fake": -1.0}
    step = 0
    for epoch in range(1, int(cfg["epochs"]) + 1):
        model.train()
        epoch_start = time.time()
        sums = {"loss": 0.0, "ce": 0.0, "kd_logit": 0.0, "kd_hidden": 0.0, "kd_attn": 0.0}
        seen = correct = 0
        for input_ids, mask, labels in D.batches(train_split, int(cfg["batch_size"]), True,
                                                 generator):
            factor = lr_factor(step, total_steps, warmup_steps)
            for group, base in zip(optimizer.param_groups, base_lrs):
                group["lr"] = base * factor
            if use_aux:
                logits, aux = model(input_ids, mask, mode="fake", return_aux=True)
            else:
                logits = model(input_ids, mask, mode="fake")
            parts = {"ce": F.cross_entropy(logits, labels)}
            loss = float(cfg["ce_weight"]) * parts["ce"]
            if teacher is not None:
                with torch.no_grad():
                    if use_aux:
                        t_logits, t_aux = teacher(input_ids, mask, mode="fake", return_aux=True)
                    else:
                        t_logits = teacher(input_ids, mask, mode="fake")
                if float(cfg["kd_logit"]) > 0.0:
                    parts["kd_logit"] = logit_distillation(logits, t_logits, float(cfg["kd_temp"]))
                    loss = loss + float(cfg["kd_logit"]) * parts["kd_logit"]
                if float(cfg["kd_hidden"]) > 0.0:
                    parts["kd_hidden"] = hidden_distillation(aux["hidden"], t_aux["hidden"], mask)
                    loss = loss + float(cfg["kd_hidden"]) * parts["kd_hidden"]
                if float(cfg["kd_attn"]) > 0.0:
                    parts["kd_attn"] = attention_distillation(aux["attn_scores"],
                                                              t_aux["attn_scores"], mask)
                    loss = loss + float(cfg["kd_attn"]) * parts["kd_attn"]
            optimizer.zero_grad(set_to_none=True)
            loss.backward()
            torch.nn.utils.clip_grad_norm_(model.parameters(), 1.0)
            optimizer.step()
            step += 1
            batch = labels.shape[0]
            seen += batch
            correct += int((logits.argmax(dim=-1) == labels).sum())
            sums["loss"] += loss.item() * batch
            for key, value in parts.items():
                sums[key] += value.item() * batch
        if not math.isfinite(sums["loss"]):
            raise RuntimeError("training diverged (non-finite loss) in epoch %d" % epoch)
        val = evaluate_modes(model, val_split, int(cfg["eval_batch_size"]))
        row = {"epoch": epoch, "train_acc": correct / seen,
               "val_acc_fake": val["acc_fake"], "val_acc_int": val["acc_int"],
               "val_pred_diff": val["pred_diff"], "seconds": time.time() - epoch_start}
        row.update({"train_" + key: value / seen for key, value in sums.items()})
        history.append(row)
        write_json(out / "metrics.json", history)
        log("epoch %d: loss %.4f train acc %.4f | val fake %.4f int %.4f diff %d | %.1f s"
            % (epoch, row["train_loss"], row["train_acc"], val["acc_fake"], val["acc_int"],
               val["pred_diff"], row["seconds"]))
        if val["acc_fake"] > best["val_acc_fake"]:
            best = {"epoch": epoch, "val_acc_fake": val["acc_fake"]}
            M.save_checkpoint(out / "best.pt", model,
                              {"task": task.name, "epoch": epoch, "val_acc_fake": val["acc_fake"],
                               "max_length": int(cfg["max_length"])})
    M.save_checkpoint(out / "last.pt", model,
                      {"task": task.name, "epoch": int(cfg["epochs"]),
                       "max_length": int(cfg["max_length"])})
    train_seconds = time.time() - started

    best_model = M.load_checkpoint(out / "best.pt", device)
    final = full_evaluation(best_model, task, device, int(cfg["op_error_sentences"]),
                            int(cfg["eval_batch_size"]))
    final.update({
        "run": out.as_posix(),
        "checkpoint": (out / "best.pt").as_posix(),
        "best_epoch": best["epoch"],
        "epochs": int(cfg["epochs"]),
        "ffn_act": cfg["ffn_act"],
        "bits": int(cfg["bits"]),
        "seed": int(cfg["seed"]),
        "calibrated_step_sizes": calibrated,
        "train_seconds": train_seconds,
        "wall_seconds": time.time() - started,
    })
    write_json(out / "final.json", final)
    return final
