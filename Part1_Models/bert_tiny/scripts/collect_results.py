"""Rebuild the accuracy summary of both tasks from the training run directories.

Run from the repository root:

    python -B Part1_Models/bert_tiny/scripts/collect_results.py

Reads config.json, metrics.json and final.json of every run under
Part1_Models/bert_tiny/work/runs/ and writes

    Part1_Models/bert_tiny/results/accuracy_summary.json
    Part1_Models/bert_tiny/results/accuracy_tables.md

Every number in the two files is read from the run files. With --check the
accuracies of the older hand-assembled summaries (sst2_final.json and
ag_news_final.json) are compared with the run files; the exit code is 1 if
any value disagrees.
"""

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

NLP = Path(__file__).resolve().parents[1]
REPO = NLP.parents[1]
RUNS = NLP / "work" / "runs"
RESULTS = NLP / "results"

# Experiment id -> (description, candidate run directories). With more than
# one candidate the run with the highest validation accuracy is selected.
EXPERIMENTS: Dict[str, List[Tuple[str, str, List[str]]]] = {
    "sst2": [
        ("E0", "FP32 GELU", ["sst2_e0_fp32_gelu"]),
        ("E1", "FP32 ReLU", ["sst2_e1_fp32_relu"]),
        ("E2", "W4A4 linear", ["sst2_e2_w4a4_linear"]),
        ("E3", "W4A4 linear + attention", ["sst2_e3_w4a4_linear_attention"]),
        ("E4", "W4A4 all (final)", ["sst2_e4_w4a4_all"]),
    ],
    "ag_news": [
        ("A1", "FP32 ReLU teacher", [
            "ag_news_a1_fp32_relu_lr5e-5",
            "ag_news_a1_fp32_relu_lr1e-4",
            "ag_news_a1_fp32_relu_lr2e-4",
        ]),
        ("A2", "W4A4 all (final)", ["ag_news_a2_w4a4_all"]),
        ("A3", "W4A4 linear + attention", ["ag_news_a3_w4a4_linear_attention"]),
    ],
}
FINAL = {"sst2": "E4", "ag_news": "A2"}
TASK_TITLES = {"sst2": "SST-2", "ag_news": "AG News"}
SPLITS = ("val", "test")
# Keys of config.json["train"] that may differ between seeds of one config.
SEED_KEYS = ("seed", "out")


def load_json(path: Path) -> Any:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def run_names() -> List[str]:
    """All run directories that hold a finished run."""
    return sorted(p.name for p in RUNS.iterdir() if (p / "final.json").is_file())


def split_row(d: Dict[str, Any]) -> Dict[str, Any]:
    """The accuracy fields of one evaluation split of final.json."""
    keys = ("n", "correct_fake", "acc_fake", "correct_int", "acc_int", "pred_diff", "max_logit_diff")
    return {k: d[k] for k in keys}


def max_op_error(final: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Largest per-op error recorded by the training run (None for FP32 runs)."""
    op = final.get("op_error") or {}
    if not op:
        return None
    worst = max(op, key=lambda k: op[k]["max_abs_error"])
    out = {"max_abs_error": op[worst]["max_abs_error"], "dtype": worst,
           "meets_target": all(v["meets_target"] for v in op.values())}
    for key in ("sentences", "target", "ops_per_sentence"):
        if key in op[worst]:
            out[key] = op[worst][key]
    return out


def read_run(name: str) -> Dict[str, Any]:
    """Summary of one run directory."""
    d = RUNS / name
    final = load_json(d / "final.json")
    train = load_json(d / "config.json")["train"]
    metrics = load_json(d / "metrics.json")
    last = metrics[-1]
    row: Dict[str, Any] = {
        "run": name,
        "task": final["task"],
        "seed": final["seed"],
        "ffn_act": final["ffn_act"],
        "bits": final["bits"],
        "quant_groups": final["quant_groups"],
        "lr": train["lr"],
        "kd": {k: train[k] for k in ("ce_weight", "kd_logit", "kd_hidden", "kd_attn")},
        "init": train.get("init"),
        "teacher": train.get("teacher"),
        "epochs": final["epochs"],
        "best_epoch": final["best_epoch"],
    }
    for split in SPLITS:
        if split in final:
            row[split] = split_row(final[split])
    row["last_epoch"] = {"epoch": last["epoch"], "val_acc_fake": last["val_acc_fake"],
                         "val_acc_int": last["val_acc_int"], "val_pred_diff": last["val_pred_diff"]}
    row["val_acc_fake_per_epoch"] = {str(m["epoch"]): m["val_acc_fake"] for m in metrics}
    row["wall_seconds"] = final["wall_seconds"]
    row["op_error"] = max_op_error(final)
    return row


def config_key(name: str) -> str:
    """The training configuration of a run without the seed and output path."""
    cfg = load_json(RUNS / name / "config.json")
    train = {k: v for k, v in cfg["train"].items() if k not in SEED_KEYS}
    return json.dumps({"model": cfg["model"], "train": train}, sort_keys=True)


def seed_spread(final_run: str, rows: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Min / max / mean over all runs that differ from final_run only in the seed."""
    key = config_key(final_run)
    names = [n for n in rows if config_key(n) == key]
    names.sort(key=lambda n: rows[n]["seed"])
    out: Dict[str, Any] = {"runs": names, "seeds": [rows[n]["seed"] for n in names]}
    for split in SPLITS:
        if split not in rows[final_run]:
            continue
        out[split] = {}
        for mode in ("fake", "int"):
            acc = [rows[n][split]["acc_" + mode] for n in names]
            out[split][mode] = {
                "correct": [rows[n][split]["correct_" + mode] for n in names],
                "acc": acc, "min": min(acc), "max": max(acc), "mean": sum(acc) / len(acc),
            }
    return out


def task_summary(task: str, rows: Dict[str, Dict[str, Any]]) -> Dict[str, Any]:
    """Experiment table, extra runs and seed spread of one task."""
    table: List[Dict[str, Any]] = []
    used: List[str] = []
    for exp, description, candidates in EXPERIMENTS[task]:
        best = max(candidates, key=lambda n: rows[n]["val"]["acc_fake"])
        entry = {"id": exp, "description": description, "final": exp == FINAL[task]}
        if len(candidates) > 1:
            entry["selected_from"] = candidates
            entry["selection_rule"] = "highest val acc_fake"
        entry.update(rows[best])
        table.append(entry)
        used.append(best)
    final_run = next(e["run"] for e in table if e["final"])
    extra = [r for n, r in sorted(rows.items()) if r["task"] == task and n not in used]
    return {
        "task": task,
        "splits": [s for s in SPLITS if s in rows[final_run]],
        "experiments": table,
        "extra_runs": extra,
        "final_model": {"experiment": FINAL[task], "run": final_run,
                        "checkpoint": load_json(RUNS / final_run / "final.json")["checkpoint"],
                        "seed_spread": seed_spread(final_run, rows)},
    }


def build_summary() -> Dict[str, Any]:
    rows = {n: read_run(n) for n in run_names()}
    return {
        "generated_by": "Part1_Models/bert_tiny/scripts/collect_results.py",
        "source": "Part1_Models/bert_tiny/work/runs/<run>/{config,metrics,final}.json",
        "tasks": {task: task_summary(task, rows) for task in EXPERIMENTS},
    }


def acc_cell(d: Dict[str, Any], mode: str) -> str:
    return "%.4f (%d/%d)" % (d["acc_" + mode], d["correct_" + mode], d["n"])


def table_row(label: str, r: Dict[str, Any], splits: List[str]) -> List[str]:
    cells = [label, "`%s`" % r["run"], str(r["seed"])]
    for split in splits:
        cells += [acc_cell(r[split], "fake"), acc_cell(r[split], "int"), str(r[split]["pred_diff"])]
    op = r["op_error"]
    cells += ["%d / %d" % (r["best_epoch"], r["epochs"]),
              "%.4f" % r["last_epoch"]["val_acc_int"],
              "%.0f" % r["wall_seconds"],
              "%.2e" % op["max_abs_error"] if op else "-"]
    return cells


def markdown_table(summary: Dict[str, Any]) -> List[str]:
    """One GitHub Markdown table: experiments first, then the extra runs."""
    splits = summary["splits"]
    head = ["Experiment", "Run", "Seed"]
    for split in splits:
        head += [split + " fake", split + " int", split + " pred diff"]
    head += ["Best epoch / epochs", "Last-epoch val int", "Wall s", "Max op error"]
    rows = [table_row("%s %s" % (e["id"], e["description"]), e, splits) for e in summary["experiments"]]
    rows += [table_row("extra", r, splits) for r in summary["extra_runs"]]
    lines = ["| " + " | ".join(head) + " |", "|" + "|".join(" --- " for _ in head) + "|"]
    lines += ["| " + " | ".join(row) + " |" for row in rows]
    return lines


def markdown(summary: Dict[str, Any]) -> str:
    out: List[str] = []
    for task, s in summary["tasks"].items():
        out += ["### %s" % TASK_TITLES[task], ""] + markdown_table(s) + [""]
        spread = s["final_model"]["seed_spread"]
        for split in s["splits"]:
            v = spread[split]["int"]
            out.append("Seed spread of %s on %s (int mode, seeds %s): min %.4f, max %.4f, mean %.4f." % (
                s["final_model"]["experiment"], split, ", ".join(str(x) for x in spread["seeds"]),
                v["min"], v["max"], v["mean"]))
        out.append("")
    return "\n".join(out)


FLAT_KEYS = ("n", "correct_fake", "acc_fake", "correct_int", "acc_int", "pred_diff",
             "max_logit_diff", "best_epoch", "epochs", "seed", "lr", "ffn_act", "quant_groups")


def same(old: Any, new: Any, digits: Optional[int] = None) -> bool:
    if digits is not None:
        return round(new, digits) == old
    return old == new


def compare_entry(where: str, old: Dict[str, Any], row: Dict[str, Any]) -> Tuple[int, List[str]]:
    """Compare one old entry that names a run with the row read from that run."""
    pairs: List[Tuple[str, Any, Any, Optional[int]]] = []
    primary = "val" if "val" in row else SPLITS[-1]
    for key in FLAT_KEYS:
        if key in old:
            pairs.append((key, old[key], row[key] if key in row else row[primary][key], None))
    for split in SPLITS:
        if isinstance(old.get(split), dict) and "n" in old[split]:
            pairs += [("%s.%s" % (split, k), v, row[split][k], None) for k, v in old[split].items()]
    if "wall_seconds" in old:
        pairs.append(("wall_seconds", old["wall_seconds"], row["wall_seconds"], 1))
    if "op_error_float32_max" in old:
        pairs.append(("op_error_float32_max", old["op_error_float32_max"], row["op_error"]["max_abs_error"], None))
    if "val_acc_fake_per_epoch" in old:
        pairs.append(("val_acc_fake_per_epoch", old["val_acc_fake_per_epoch"],
                      list(row["val_acc_fake_per_epoch"].values()), None))
    bad = ["%s.%s: summary %r, run %s %r" % (where, k, o, row["run"], n)
           for k, o, n, digits in pairs if not same(o, n, digits)]
    return len(pairs), bad


def walk(where: str, node: Any, rows: Dict[str, Dict[str, Any]]) -> Tuple[int, List[str]]:
    """Compare every dictionary below node whose "run" names a run directory."""
    count, bad = 0, []
    if isinstance(node, dict):
        run = node.get("run") or str(Path(node.get("checkpoint") or "").parent)
        if isinstance(run, str) and Path(run).name in rows:
            count, bad = compare_entry(where, node, rows[Path(run).name])
        children = list(node.items())
    elif isinstance(node, list):
        children = [(str(i), v) for i, v in enumerate(node)]
    else:
        children = []
    for key, value in children:
        c, b = walk("%s.%s" % (where, key), value, rows)
        count, bad = count + c, bad + b
    return count, bad


def listed(where: str, old: Any, new: Any) -> Tuple[int, List[str]]:
    return 1, ([] if old == new else ["%s: summary %r, runs %r" % (where, old, new)])


def check_old(summary: Dict[str, Any]) -> Tuple[int, List[str]]:
    """Compare sst2_final.json and ag_news_final.json with the run files."""
    rows = {n: read_run(n) for n in run_names()}
    checks: List[Tuple[int, List[str]]] = []
    sst2 = load_json(RESULTS / "sst2_final.json")
    ag = load_json(RESULTS / "ag_news_final.json")
    checks.append(walk("sst2_final.json", sst2, rows))
    checks.append(walk("ag_news_final.json", ag, rows))
    for exp in summary["tasks"]["sst2"]["experiments"]:
        old = sst2["accuracy_table"][exp["id"]]["run"]
        checks.append(listed("sst2_final.json.accuracy_table.%s.run" % exp["id"], old, exp["run"]))
    for exp in summary["tasks"]["ag_news"]["experiments"]:
        old = ag["accuracy_table"][exp["id"]]["run"]
        checks.append(listed("ag_news_final.json.accuracy_table.%s.run" % exp["id"], old, exp["run"]))
    spread = summary["tasks"]["sst2"]["final_model"]["seed_spread"]["val"]["int"]
    old = sst2["e4_seed_spread"]
    for key, new in (("acc_int", spread["acc"]), ("correct_int", spread["correct"]),
                     ("min", spread["min"]), ("max", spread["max"]), ("mean", spread["mean"])):
        checks.append(listed("sst2_final.json.e4_seed_spread." + key, old[key], new))
    spread = summary["tasks"]["ag_news"]["final_model"]["seed_spread"]
    old = ag["a2_seed_check"]
    checks.append(listed("ag_news_final.json.a2_seed_check.test_acc_int", old["test_acc_int"], spread["test"]["int"]["acc"]))
    checks.append(listed("ag_news_final.json.a2_seed_check.test_correct_int", old["test_correct_int"], spread["test"]["int"]["correct"]))
    checks.append(listed("ag_news_final.json.a2_seed_check.val_acc_fake", old["val_acc_fake"], spread["val"]["fake"]["acc"]))
    a2 = rows[summary["tasks"]["ag_news"]["final_model"]["run"]]
    for name, split in (("val_recheck", "val"), ("test_recheck", "test")):
        for key, value in ag["final_model"]["full_op_error_check"][name].items():
            checks.append(listed("ag_news_final.json.final_model.full_op_error_check.%s.%s" % (name, key),
                                 value, a2[split][key]))
    checks.append(listed("ag_news_final.json.teacher_choice.run", ag["teacher_choice"]["run"],
                         summary["tasks"]["ag_news"]["experiments"][0]["run"]))
    return sum(c for c, _ in checks), [m for _, b in checks for m in b]


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--check", action="store_true",
                        help="compare sst2_final.json and ag_news_final.json with the run files")
    args = parser.parse_args()
    summary = build_summary()
    RESULTS.mkdir(parents=True, exist_ok=True)
    with open(RESULTS / "accuracy_summary.json", "w", encoding="utf-8", newline="\n") as f:
        json.dump(summary, f, indent=2)
        f.write("\n")
    with open(RESULTS / "accuracy_tables.md", "w", encoding="utf-8", newline="\n") as f:
        f.write(markdown(summary))
    print("wrote", (RESULTS / "accuracy_summary.json").relative_to(REPO).as_posix())
    print("wrote", (RESULTS / "accuracy_tables.md").relative_to(REPO).as_posix())
    if not args.check:
        return 0
    count, bad = check_old(summary)
    for message in bad:
        print("DISAGREE", message)
    print("check: %d values compared, %d disagreements" % (count, len(bad)))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
