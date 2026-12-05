"""Collect the hardware evidence of the NLP +alpha into one summary and tables.

    python Part1_Models/bert_tiny/scripts/hw_report.py

Reads results/rtl_real.json (scripts/run_rtl.py), the sentence manifests below
work/cases, results/replay_<task>.json (scripts/replay_from_rtl.py) and
results/dataset_cycles_<task>.json (scripts/dataset_cycles.py) and writes
results/hw_summary.json and results/hw_tables.md. Every number is copied or
summed from those files; nothing is typed in here except the cycle count of
the course conv testbench, which is quoted from docs/results/part4.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path
from typing import Any, Dict, List

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from nlpmap import part5  # noqa: E402
from nlpmap import rtlsim  # noqa: E402
from nlpmap import schedule as S  # noqa: E402

REPO = Path(__file__).resolve().parents[3]
RESULTS = REPO / "Part1_Models/bert_tiny/results"
CASES = REPO / "Part1_Models/bert_tiny/work/cases"
TASKS = ("sst2", "ag_news")
# docs/results/part4/simulation.log: "cycles=3430" for one conv layer of
# 9 taps x 36 input positions on the same 8x8 array (hardware/tb/core_tb.v).
# That testbench is written for verification: it waits for array_busy and reads
# every intermediate word back, so the figure is context, not a tuned schedule.
CONV_BASELINE = {"cycles": 3430, "executes": 9 * 36, "array_macs": 9 * 36 * 64,
                 "note": "course verification testbench, includes read-back checks and array_busy waits"}


def load(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def op_group(name: str, kind: str) -> str:
    if name in ("pooler", "classifier"):
        return "head"
    return name.split(".")[-1] if kind == "linear" else kind


def sentence_rows(rtl: Dict[str, Any], replays: Dict[str, Any]) -> List[Dict[str, Any]]:
    rows = []
    for task in TASKS:
        for sdir in sorted((CASES / task).glob("s*")):
            manifest = load(sdir / "sentence.json")
            prefix = "%s/%s/" % (task, sdir.name)
            expected = [prefix + op["dir"] for op in manifest["ops"]]
            ops = {rel: rtl["ops"][rel] for rel in expected if rel in rtl["ops"]}
            cycles = sum(int(r.get("cycles") or 0) for r in ops.values())
            array_macs = sum(int(r["schedule"]["array_macs"]) for r in ops.values() if "schedule" in r)
            replay = next((r for r in (replays.get(task) or {}).get("reports", [])
                           if r.get("index") == manifest["index"]), {})
            stages: Dict[str, int] = {}
            groups: Dict[str, int] = {}
            for r in ops.values():
                if "schedule" not in r:
                    continue
                for name, value in r["schedule"]["stage_cycles"].items():
                    stages[name] = stages.get(name, 0) + int(value)
                stages["idle"] = stages.get("idle", 0) + int(r["schedule"]["idle_cycles"])
                group = op_group(r["name"], r["kind"])
                groups[group] = groups.get(group, 0) + int(r["cycles"])
            rows.append({
                "task": task, "index": manifest["index"], "tokens": manifest["T"],
                "selection": manifest["selection"], "text": manifest["text"].strip(),
                "ops": len(expected), "ops_simulated": len(ops),
                "ops_passed": sum(bool(r.get("pass")) for r in ops.values()),
                "results_compared": sum(int(r.get("results") or 0) for r in ops.values()),
                "mismatches": sum(max(0, int(r.get("mismatches") or 0)) for r in ops.values()),
                "cycles": cycles, "array_macs": array_macs,
                "useful_macs": manifest["total_useful_macs"],
                "array_macs_per_cycle": array_macs / cycles if cycles else 0.0,
                "latency_ms_at_fmax": part5.latency_ms(cycles),
                "latency_ms_at_50mhz": part5.latency_ms(cycles, part5.POWER_CLOCK_MHZ),
                "energy_mj_at_50mhz": part5.energy_mj(cycles),
                "label": manifest["label"], "prediction_int": manifest["prediction_int"],
                "prediction_rtl": replay.get("prediction_rtl"),
                "max_abs_logit_diff": replay.get("max_abs_logit_diff"),
                "replay_passed": replay.get("passed"),
                "max_bias_taps": max(int(op["bias_taps_max"]) for op in manifest["ops"]),
                "sim_seconds": round(sum(float(r.get("sim_seconds") or 0) for r in ops.values()), 1),
                "stage_cycles": stages, "group_cycles": groups,
            })
    return rows


def tables(summary: Dict[str, Any]) -> str:
    lines = ["### Real sentences on the RTL", "",
             "| Task | Sentence | Tokens | Ops bit-exact | Results compared | Mismatches | "
             "Clocks | Time at 67.91 / 50 MHz | Energy at 50 MHz | MAC/clock | "
             "Label | Integer model | From RTL outputs | Logit difference |",
             "|---|---|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for r in summary["sentences"]:
        lines.append("| %s | %d | %d | %d / %d | %s | %d | %s | %.2f / %.2f ms | %.2f mJ | %.1f | %d | %d | %s | %s |" % (
            r["task"], r["index"], r["tokens"], r["ops_passed"], r["ops"],
            format(r["results_compared"], ","), r["mismatches"], format(r["cycles"], ","),
            r["latency_ms_at_fmax"], r["latency_ms_at_50mhz"], r["energy_mj_at_50mhz"],
            r["array_macs_per_cycle"],
            r["label"], r["prediction_int"], r["prediction_rtl"], r["max_abs_logit_diff"]))
    t = summary["totals"]
    lines += ["", "Total: %d sentences, %d of %d ops bit-exact, %s results compared, %d mismatches, "
              "%s simulated clocks. Recorded RTL matches pinned source: %s." % (
                  t["sentences"], t["ops_passed"], t["ops"],
                  format(t["results_compared"], ","), t["mismatches"], format(t["cycles"], ","),
                  summary["rtl"].get("source_matches_provenance", "not recorded in legacy report")),
              "", "Time is the program length divided by the clock: 67.91 MHz is the slow-corner Fmax "
              "estimate of `corelet`, 50 MHz the clock of the power estimate (184.76 mW, vectorless). "
              "SRAM timing, the controller and the host-side steps between the 22 calls are not included.", ""]
    for task in TASKS:
        d = summary["datasets"].get(task)
        if not d:
            continue
        lines += ["### %s: all %d sentences of the %s split (exact program lengths)" % (
            task, d["sentences"], d["split"]), "",
            "| Quantity | Mean | Median | Max |", "|---|---|---|---|",
            "| Tokens | %.1f | %.0f | %d |" % (d["tokens"]["mean"], d["tokens"]["median"], d["tokens"]["max"]),
            "| Clocks per sentence | %s | %s | %s |" % (
                format(round(d["cycles"]["mean"]), ","), format(round(d["cycles"]["median"]), ","),
                format(d["cycles"]["max"], ",")),
            "| Time at 67.91 MHz | %.2f ms | %.2f ms | %.2f ms |" % (
                d["latency_ms_at_fmax"]["mean"], d["latency_ms_at_fmax"]["median"],
                d["latency_ms_at_fmax"]["max"]),
            "| Time at 50 MHz | %.2f ms | | %.2f ms |" % (
                d["latency_ms_at_50mhz"]["mean"], d["latency_ms_at_50mhz"]["max"]),
            "| Energy at 50 MHz, 184.76 mW | %.2f mJ | | %.2f mJ |" % (
                d["energy_mj_at_50mhz"]["mean"], d["energy_mj_at_50mhz"]["max"]),
            "", "Array programs per second at 67.91 MHz: %.0f. Array MACs per clock: %.1f "
            "(%.0f%% of the 64 MAC/clock peak). Functional model: %d sentences, %s values, %d mismatches." % (
                d["sentences_per_second_at_fmax"], d["array_macs_per_cycle"], 100 * d["share_of_peak"],
                len(d["functional_model"]["sentences"]),
                format(d["functional_model"]["values_compared"], ","),
                d["functional_model"]["mismatches"]), ""]
    return "\n".join(lines) + "\n"


def main() -> int:
    rtl = load(RESULTS / "rtl_real.json")
    if rtl is None:
        print("results/rtl_real.json is missing: run scripts/run_rtl.py first")
        return 2
    replays = {task: load(RESULTS / ("replay_%s.json" % task)) for task in TASKS}
    rows = sentence_rows(rtl, replays)
    conv = dict(CONV_BASELINE, array_macs_per_cycle=CONV_BASELINE["array_macs"] / CONV_BASELINE["cycles"])
    current = rtlsim.rtl_fingerprint()
    if rtl["rtl"].get("source_digest") != current["source_digest"]:
        print("the RTL or the testbench changed since results/rtl_real.json was written")
        return 2
    summary = {
        "platform": part5.summary(), "rtl": rtl["rtl"], "simulator": rtl["simulator"],
        "course_conv_testbench": conv,
        "latencies_of_the_schedule": {"xmem_read_to_token": S.READ_TO_POP,
                                      "execute_to_ofifo": S.EXECUTE_TO_OFIFO},
        "totals": {
            "sentences": len(rows), "ops": sum(r["ops"] for r in rows),
            "ops_passed": sum(r["ops_passed"] for r in rows),
            "results_compared": sum(r["results_compared"] for r in rows),
            "mismatches": sum(r["mismatches"] for r in rows),
            "cycles": sum(r["cycles"] for r in rows),
            "replays_passed": sum(bool(r["replay_passed"]) for r in rows),
            "sim_cpu_hours": round(sum(r["sim_seconds"] for r in rows) / 3600, 2)},
        "sentences": rows,
        "datasets": {task: load(RESULTS / ("dataset_cycles_%s.json" % task)) for task in TASKS},
    }
    (RESULTS / "hw_summary.json").write_text(json.dumps(summary, indent=1) + "\n", encoding="utf-8")
    (RESULTS / "hw_tables.md").write_text(tables(summary), encoding="utf-8", newline="\n")
    print(tables(summary))
    t = summary["totals"]
    ok = t["ops_passed"] == t["ops"] and t["mismatches"] == 0 and t["replays_passed"] == t["sentences"]
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
