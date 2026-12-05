"""Extract Part 5 results from a finished Quartus package into docs/results/part5/<run-id>/.

  python -B -m fpga.scripts.summarize_quartus artifacts/fpga/<run-id> [--out-root DIR]

Every number in summary.json/summary.md is copied verbatim from a report table of that run
(output_files/course_corelet.{flow,map,fit,sta,pow}.rpt and *.summary); nothing is computed except
min/max selection and counts. Copies the *.summary files, flow.rpt, an excerpt of the key report
tables and every warning message next to the summary.
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path
import re
import shutil
import sys

ROOT = Path(__file__).resolve().parents[2]
REV = "course_corelet"


def parse_tables(text):
    """Return {title: [rows]} for Quartus plain-text tables; rows are lists of stripped cells."""
    lines = text.splitlines()
    tables, i = {}, 0
    while i < len(lines) - 2:
        if (lines[i].startswith("+-") and lines[i + 1].startswith(";") and lines[i + 2].startswith("+-")
                and lines[i + 1].count(";") == 2):
            title = lines[i + 1].strip("; ").strip()
            rows, j = [], i + 3
            while j < len(lines) and (lines[j].startswith(";") or lines[j].startswith("+-")):
                if lines[j].startswith(";"):
                    rows.append([c.strip() for c in lines[j].strip()[1:-1].split(";")])
                j += 1
            tables.setdefault(title, rows)
            i = j
        else:
            i += 1
    return tables


def kv(rows):
    return {r[0]: r[1] for r in rows if len(r) >= 2}


def table_block(text, title):
    """Raw text of one table (for the excerpt file)."""
    lines = text.splitlines()
    for i, line in enumerate(lines):
        if line.startswith(";") and line.strip("; ").strip() == title and i and lines[i - 1].startswith("+-"):
            j = i + 1
            while j < len(lines) and (lines[j].startswith(";") or lines[j].startswith("+-")):
                j += 1
            k = j
            while k < len(lines) and lines[k].strip() and not lines[k].startswith("+-"):
                k += 1  # trailing notes
            return "\n".join(lines[i - 1:k])
    return None


def mhz(s):
    m = re.match(r"([0-9.]+) MHz", s or "")
    return float(m.group(1)) if m else None


def num(s):
    try:
        return float(s.replace(",", ""))
    except (AttributeError, ValueError):
        return None


def worst_paths(sta, models):
    out = {}
    for model in models:
        rows = sta.get(f"{model} Setup: 'corelet_clk'", [])
        if len(rows) > 1:
            out[model] = dict(zip(rows[0], rows[1]))
    return out


def messages(text):
    out = []
    for line in text.splitlines():
        m = re.match(r"\s*(Critical Warning|Warning|Error) \((\d+)\): (.*)", line)
        if m:
            out.append((m.group(1), m.group(2), m.group(3)))
    return out


def summarize(pkg):
    pkg = Path(pkg)
    od = pkg / "project/output_files"
    rpt = {s: (od / f"{REV}.{s}.rpt").read_text(encoding="utf-8", errors="replace")
           for s in ("flow", "map", "fit", "sta", "pow")}
    t = {s: parse_tables(x) for s, x in rpt.items()}
    flow = kv(t["flow"].get("Flow Summary", []))
    fit = kv(t["fit"].get("Fitter Summary", []))
    resources = {k: fit.get(k) for k in (
        "Total logic elements", "Total combinational functions", "Dedicated logic registers", "Total registers",
        "Total pins", "Total virtual pins", "Total memory bits", "Embedded Multiplier 9-bit elements", "Total PLLs")}
    fit_status = fit.get("Fitter Status")

    sta = t["sta"]
    models = []
    for title in sta:
        m = re.fullmatch(r"(.+ Model) Setup Summary", title)
        if not m:
            continue
        model = m.group(1)

        def first(kind):
            rows = sta.get(f"{model} {kind} Summary", [])
            return rows[1] if len(rows) > 1 else None
        fmax_rows = sta.get(f"{model} Fmax Summary", [])
        fmax = fmax_rows[1] if len(fmax_rows) > 1 and len(fmax_rows[1]) >= 3 else None
        entry = {"model": model,
                 "fmax": fmax[0] if fmax else None, "restricted_fmax": fmax[1] if fmax else None,
                 "fmax_note": (fmax[3] if fmax and len(fmax) > 3 else None) or None,
                 "fmax_clock": fmax[2] if fmax else None}
        for kind in ("Setup", "Hold", "Recovery", "Removal", "Minimum Pulse Width"):
            row = first(kind)
            key = kind.lower().replace(" ", "_")
            entry[f"{key}_slack_ns"] = row[1] if row and len(row) > 1 and row[0] == "corelet_clk" else None
            entry[f"{key}_tns"] = row[2] if row and len(row) > 2 and row[0] == "corelet_clk" else None
        models.append(entry)
    with_fmax = [m for m in models if mhz(m["restricted_fmax"]) is not None]
    slowest = min(with_fmax, key=lambda m: mhz(m["restricted_fmax"])) if with_fmax else None
    unconstrained = kv(sta.get("Unconstrained Paths Summary", [])[1:])
    multicorner = sta.get("Multicorner Timing Analysis Summary", [])
    clocks = sta.get("Clocks", [])

    pw = t["pow"]
    pow_sum = kv(pw.get("Power Analyzer Summary", []))
    settings = kv(pw.get("Power Analyzer Settings", [])[1:])
    op = kv(pw.get("Operating Conditions Used", [])[1:])
    acts = pw.get("Signal Activities", [])
    act_rows = {r[0]: r for r in acts[1:] if len(r) >= 6}
    pkg_ports = (pkg / "ports.tcl").read_text(encoding="utf-8")
    toggle_bits = re.search(r"set course_toggle_inputs \{([^}]*)\}", pkg_ports).group(1).split()
    inactive_bits = re.search(r"set course_inactive_inputs \{([^}]*)\}", pkg_ports).group(1).split()
    found = [b for b in toggle_bits if b in act_rows]
    node_assigned = [b for b in found if act_rows[b][3] == "Node assignment" and act_rows[b][5] == "Node assignment"]
    rates = sorted({act_rows[b][2] for b in found})
    activity = {
        "toggle_input_bits_assigned": len(toggle_bits),
        "toggle_input_bits_in_signal_activities": len(found),
        "toggle_input_bits_with_node_assignment_source": len(node_assigned),
        "toggle_input_bits_absent_from_netlist": [b for b in toggle_bits if b not in act_rows],
        "toggle_rates_mtps_seen": rates,
        "static_probabilities_seen": sorted({act_rows[b][4] for b in found}),
        "inactive_inputs": {b: (act_rows[b][2], act_rows[b][4], act_rows[b][3]) if b in act_rows else None
                            for b in inactive_bits},
        "clk": act_rows.get("clk", [None] * 6)[1:6],
    }
    conf_rows = pw.get("Confidence Metric Details", [])

    warns = {}
    for stage in ("map", "fit", "sta", "pow"):
        for sev, mid, msg in messages(rpt[stage]):
            w = warns.setdefault(f"{sev} ({mid})", {"stages": [], "count": 0, "first": msg})
            w["count"] += 1
            if stage not in w["stages"]:
                w["stages"].append(stage)
    errors = sum(v["count"] for k, v in warns.items() if k.startswith("Error"))

    reg2reg = []
    for f in sorted((pkg / "reg2reg").glob("*.fmax.txt")):
        rows = [r for rows in parse_tables(f.read_text(encoding="utf-8", errors="replace")).values() for r in rows]
        data = [r for r in rows if len(r) >= 3 and mhz(r[0]) is not None]
        setup = (pkg / "reg2reg" / f.name.replace(".fmax.txt", ".setup.txt"))
        worst = None
        if setup.is_file():
            srows = [r for rows in parse_tables(setup.read_text(encoding="utf-8", errors="replace")).values()
                     for r in rows if len(r) >= 3 and num(r[0]) is not None]
            worst = {"slack_ns": srows[0][0], "from": srows[0][1], "to": srows[0][2]} if srows else None
        reg2reg.append({"model": f.name[:-len(".fmax.txt")].replace("_", " "),
                        "fmax": data[0][0] if data else None, "restricted_fmax": data[0][1] if data else None,
                        "worst_setup_path": worst, "source": f"reg2reg/{f.name}"})

    manifest = json.loads((pkg / "manifest.json").read_text(encoding="utf-8"))
    sources = {s: str((od / f"{REV}.{s}.rpt")) for s in rpt}
    return {
        "schema": "part5-quartus-summary-v1",
        "run_id": pkg.name,
        "quartus_version": flow.get("Quartus Prime Version"),
        "flow_status": flow.get("Flow Status"),
        "fitter_status": fit_status,
        "device": {"family": flow.get("Family"), "device": flow.get("Device"),
                   "timing_models": flow.get("Timing Models"), "top": flow.get("Top-level Entity Name")},
        "resources": resources,
        "timing": {"clock_constraint": clocks[1] if len(clocks) > 1 else None,
                   "models": models,
                   "slowest_model": slowest["model"] if slowest else None,
                   "slowest_fmax": slowest["fmax"] if slowest else None,
                   "slowest_restricted_fmax": slowest["restricted_fmax"] if slowest else None,
                   "multicorner_summary": multicorner,
                   "unconstrained_paths": unconstrained,
                   "worst_setup_paths": worst_paths(sta, [m["model"] for m in models]),
                   "supplementary_reg2reg_io_paths_cut": reg2reg},
        "power": {"total_thermal": pow_sum.get("Total Thermal Power Dissipation"),
                  "core_dynamic_thermal": pow_sum.get("Core Dynamic Thermal Power Dissipation"),
                  "core_static_thermal": pow_sum.get("Core Static Thermal Power Dissipation"),
                  "io_thermal": pow_sum.get("I/O Thermal Power Dissipation"),
                  "confidence": pow_sum.get("Power Estimation Confidence"),
                  "power_models": pow_sum.get("Power Models"),
                  "settings": {k: settings.get(k) for k in (
                      "Default Power Input I/O Toggle Rate", "Default Power Toggle Rate", "Use vectorless estimation",
                      "Use Input Files", "Device Power Characteristics", "Automatically Compute Junction Temperature",
                      "Specified Junction Temperature", "Ambient Temperature", "Board thermal model")},
                  "operating_conditions": op,
                  "input_activity": activity,
                  "confidence_metric_rows": conf_rows},
        "messages": {"errors": errors, "by_id": warns},
        "package": {"git": manifest.get("git"), "counts": manifest.get("counts"),
                    "rtl_closure": manifest.get("rtl_closure"), "rtl_sources": manifest.get("rtl_sources"),
                    "clock": manifest.get("clock"), "toggle_rate_semantics": manifest.get("toggle_rate_semantics")},
        "sources": sources,
    }, rpt


EXCERPT_TABLES = {
    "flow": ["Flow Summary", "Flow Settings", "Flow Non-Default Global Settings"],
    "fit": ["Fitter Summary", "Fitter Resource Usage Summary"],
    "sta": None,  # filled with every *Fmax/Setup/Hold/Recovery/Removal/Minimum Pulse Width Summary
    "pow": ["Power Analyzer Summary", "Power Analyzer Settings", "Operating Conditions Used",
            "Thermal Power Dissipation by Block Type", "Core Dynamic Thermal Power Dissipation by Clock Domain",
            "Current Drawn from Voltage Supplies Summary", "Confidence Metric Details"],
}


def write_results(summary, rpt, pkg, out_dir):
    out_dir.mkdir(parents=True, exist_ok=True)
    od = Path(pkg) / "project/output_files"
    raw = out_dir / "reports"
    raw.mkdir(exist_ok=True)
    for f in sorted(od.glob(f"{REV}.*.summary")) + [od / f"{REV}.flow.rpt"]:
        shutil.copy2(f, raw / f.name)
    for f in ("compile.tcl", "corelet.sdc", "ports.tcl", "manifest.json", "compile.log",
              "compile.exit.txt", "compile.started-utc.txt", "compile.finished-utc.txt"):
        if (Path(pkg) / f).is_file():
            shutil.copy2(Path(pkg) / f, raw / f)
    if (Path(pkg) / "reg2reg").is_dir():
        (raw / "reg2reg").mkdir(exist_ok=True)
        for f in sorted((Path(pkg) / "reg2reg").iterdir()):
            shutil.copy2(f, raw / "reg2reg" / f.name)
        for f in ("reg2reg_sta.tcl", "reg2reg.log", "reg2reg.exit.txt"):
            if (Path(pkg) / f).is_file():
                shutil.copy2(Path(pkg) / f, raw / f)
    excerpt = []
    sta_titles = [k for k in parse_tables(rpt["sta"]) if re.search(
        r"Model (Fmax|Setup|Hold|Recovery|Removal|Minimum Pulse Width) Summary$", k)] + [
        "Clocks", "Multicorner Timing Analysis Summary", "Unconstrained Paths Summary"]
    for stage in ("flow", "map", "fit", "sta", "pow"):
        titles = sta_titles if stage == "sta" else EXCERPT_TABLES.get(stage, ["Analysis & Synthesis Summary"])
        if stage == "map":
            titles = ["Analysis & Synthesis Summary", "Analysis & Synthesis Resource Usage Summary"]
        for title in titles:
            block = table_block(rpt[stage], title)
            if block:
                excerpt.append(f"===== {REV}.{stage}.rpt : {title}\n{block}\n")
    (raw / "report_excerpts.txt").write_text("\n".join(excerpt), encoding="utf-8")
    msgs = []
    for stage in ("map", "fit", "sta", "pow"):
        for sev, mid, msg in messages(rpt[stage]):
            msgs.append(f"{stage}\t{sev} ({mid}): {msg}")
    (raw / "warnings.txt").write_text("\n".join(msgs) + "\n", encoding="utf-8")
    summary["sources"] = {k: f"{Path(v).name} (in artifacts/fpga/{Path(pkg).name}; not committed)"
                          for k, v in summary["sources"].items()}
    summary["copied_files_sha256"] = {str(f.relative_to(raw)): hashlib.sha256(f.read_bytes()).hexdigest()
                                      for f in sorted(raw.rglob("*")) if f.is_file()}
    (out_dir / "summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def markdown(s):
    tm, pw, r = s["timing"], s["power"], s["resources"]
    L = [f"# Part 5 Quartus result · {s['run_id']}", "",
         "Generated by `fpga/scripts/summarize_quartus.py`; every value is copied from the reports in "
         "[reports/](reports/) (full .rpt files stay in the git-ignored artifacts/fpga/ package).", "",
         f"- Quartus: **{s['quartus_version']}** · flow: {s['flow_status']} · errors: {s['messages']['errors']}",
         f"- Device: **{s['device']['device']}** ({s['device']['family']}), timing models: {s['device']['timing_models']}, "
         f"top: `{s['device']['top']}`",
         f"- Clock constraint: `{tm['clock_constraint'][0]}` period {tm['clock_constraint'][2]} ns "
         f"({tm['clock_constraint'][3]}), team budget, not the result", "",
         "## Fmax and slack (official .sta.rpt, I/O budgets 2 ns max / 0 ns min on all virtual pins)", "",
         "| Timing model | Fmax | Restricted Fmax | Setup slack (ns) | Hold slack (ns) | Min pulse width slack (ns) |",
         "| --- | --- | --- | --- | --- | --- |"]
    for m in tm["models"]:
        b = "**" if m["model"] == tm["slowest_model"] else ""
        L.append(f"| {b}{m['model']}{b} | {b}{m['fmax'] or 'not reported'}{b} | {b}{m['restricted_fmax'] or 'not reported'}{b} "
                 f"| {m['setup_slack_ns']} | {m['hold_slack_ns']} | {m['minimum_pulse_width_slack_ns']} |")
    L += ["", f"**Slowest model: {tm['slowest_model']} → Fmax {tm['slowest_restricted_fmax']} (restricted).** "
          "Quartus reports no Fmax panel for the fast model.", ""]
    for model, p in tm["worst_setup_paths"].items():
        L.append(f"- Worst setup path, {model}: `{p.get('From Node')}` → `{p.get('To Node')}`, slack {p.get('Slack')} ns, "
                 f"data delay {p.get('Data Delay')} ns, clock skew {p.get('Clock Skew')} ns")
    u = tm["unconstrained_paths"]
    L += ["", "Unconstrained paths: " + ", ".join(f"{k} {v}" for k, v in u.items())]
    if tm["supplementary_reg2reg_io_paths_cut"]:
        L += ["", "### Supplementary: register-to-register only (all virtual-pin paths set_false_path; "
              "[reg2reg_sta.tcl](reports/reg2reg_sta.tcl), same post-fit database)", "",
              "| Timing model | Fmax | Restricted Fmax | Worst setup path |", "| --- | --- | --- | --- |"]
        for m in tm["supplementary_reg2reg_io_paths_cut"]:
            w = m["worst_setup_path"] or {}
            L.append(f"| {m['model']} | {m['fmax']} | {m['restricted_fmax']} | `{w.get('from')}` → `{w.get('to')}` "
                     f"(slack {w.get('slack_ns')} ns) |")
    L += ["", "## Resources (Fitter Summary)", "", "| Resource | Used |", "| --- | --- |"]
    L += [f"| {k} | {v} |" for k, v in r.items()]
    a = pw["input_activity"]
    L += ["", "## Power (Power Analyzer Summary)", "", "| Item | Value |", "| --- | --- |",
          f"| Total thermal power | **{pw['total_thermal']}** |", f"| Core dynamic thermal | {pw['core_dynamic_thermal']} |",
          f"| Core static thermal | {pw['core_static_thermal']} |", f"| I/O thermal | {pw['io_thermal']} |",
          f"| Confidence | {pw['confidence']} |", f"| Power models | {pw['power_models']} |", "",
          "Settings: " + "; ".join(f"{k} = {v}" for k, v in pw["settings"].items() if v is not None), "",
          "Operating conditions: " + "; ".join(f"{k} = {v}" for k, v in pw["operating_conditions"].items() if k and v), "",
          f"Input activity: {a['toggle_input_bits_assigned']} input bits assigned 20% / 0.5; "
          f"{a['toggle_input_bits_with_node_assignment_source']} appear in Signal Activities with source "
          f"'Node assignment' at {', '.join(a['toggle_rates_mtps_seen'])} Mtransitions/s; "
          f"{len(a['toggle_input_bits_absent_from_netlist'])} absent (unused by corelet, removed by synthesis): "
          f"{' '.join(a['toggle_input_bits_absent_from_netlist'])}. reset: {a['inactive_inputs']}. clk: {a['clk']}.", "",
          "## Warnings (map/fit/sta/pow)", "", "| Message | Count | Stage | First text |", "| --- | --- | --- | --- |"]
    for k, v in s["messages"]["by_id"].items():
        L.append(f"| {k} | {v['count']} | {', '.join(v['stages'])} | {v['first'][:160]} |")
    return "\n".join(L) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("package", type=Path)
    ap.add_argument("--out-root", type=Path, default=ROOT / "docs/results/part5")
    a = ap.parse_args(argv)
    summary, rpt = summarize(a.package)
    out = a.out_root / a.package.name
    write_results(summary, rpt, a.package, out)
    (out / "summary.md").write_text(markdown(summary), encoding="utf-8")
    tm, pw = summary["timing"], summary["power"]
    print(f"SUMMARY {out}/summary.json flow={summary['flow_status']} errors={summary['messages']['errors']}")
    print(f"SLOWEST {tm['slowest_model']} fmax={tm['slowest_fmax']} restricted={tm['slowest_restricted_fmax']}")
    print(f"POWER total={pw['total_thermal']} dyn={pw['core_dynamic_thermal']} static={pw['core_static_thermal']} "
          f"io={pw['io_thermal']} confidence={pw['confidence']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
