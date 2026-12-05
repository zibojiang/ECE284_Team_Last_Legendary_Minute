"""Prepare a self-contained Quartus Prime 19.1 input package for Part 5 (top = corelet).

  python -B -m fpga.scripts.prepare_course_quartus [--out-root DIR] [--check-only]

Nothing here hand-maintains the corelet port list: it is parsed from hardware/rtl/corelet.v
(ANSI header, parameter-expression widths evaluated with the module's parameter defaults). The RTL
file set is the instantiation closure of corelet within hardware/filelists/corelet.f; filelist
entries that corelet never instantiates (the supplemental command_corelet.v and its `include) stay
out of the Quartus project. The package (default artifacts/fpga/run-<utc>-<id>/, git-ignored)
contains:
  rtl/*.v          copies of the corelet closure
  compile.tcl      copy of fpga/quartus/compile.tcl (validated: exact part, 19.1, <=4 threads)
  corelet.sdc      fpga/constraints/corelet.sdc with the derived input/output port lists filled in
  ports.tcl        derived lists: virtual pins (every bit except clk), per-bit 20% toggle inputs
                   (every input bit except clk and reset), inactive inputs (reset)
  reg2reg_sta.tcl  copy of fpga/quartus/reg2reg_sta.tcl (optional supplementary timing view)
  manifest.json    ports, counts, RTL closure, sha256 of every file, git HEAD
Then run, inside the package: quartus_sh -t compile.tcl
"""
from __future__ import annotations

import argparse
import ast
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))
import integration_sources as integration  # noqa: E402
DESIGN_ROOT = integration.design_root("team_baseline")
QUARTUS_DIR = ROOT / "fpga/quartus"
CONSTRAINTS_DIR = ROOT / "fpga/constraints"
FILELIST = DESIGN_ROOT / "hardware/filelists/corelet.f"
OUT_ROOT = ROOT / "work/quartus"
TOP = "corelet"
PART = "EP4CGX150DF31I7AD"
CLOCK_PORT = "clk"
INACTIVE_INPUTS = ("reset",)       # active-high reset: 0 toggle, probability 0
CLOCK_NAME = "corelet_clk"
CLOCK_PERIOD = "20.000"            # fixed comparison budget (ns); not the reported result
MAX_THREADS = 4                    # shared server
TOGGLE_PERCENT = "20"


def strip_comments(text):
    text = re.sub(r"/\*.*?\*/", " ", text, flags=re.S)
    return re.sub(r"//[^\n]*", " ", text)


def eval_width_expr(expr, params):
    """Evaluate a Verilog constant range expression using integer parameters only."""
    try:
        tree = ast.parse(expr.strip(), mode="eval")
    except SyntaxError as exc:
        raise ValueError(f"Unsupported range expression: {expr!r}") from exc

    def ev(node):
        if isinstance(node, ast.Expression):
            return ev(node.body)
        if isinstance(node, ast.Constant) and isinstance(node.value, int) and not isinstance(node.value, bool):
            return node.value
        if isinstance(node, ast.Name):
            if node.id not in params:
                raise ValueError(f"Unknown parameter in range expression: {node.id!r} in {expr!r}")
            return params[node.id]
        if isinstance(node, ast.UnaryOp) and isinstance(node.op, (ast.USub, ast.UAdd)):
            v = ev(node.operand)
            return -v if isinstance(node.op, ast.USub) else v
        if isinstance(node, ast.BinOp) and isinstance(node.op, (ast.Add, ast.Sub, ast.Mult, ast.Div, ast.FloorDiv)):
            a, b = ev(node.left), ev(node.right)
            if isinstance(node.op, ast.Add):
                return a + b
            if isinstance(node.op, ast.Sub):
                return a - b
            if isinstance(node.op, ast.Mult):
                return a * b
            if b == 0 or a < 0 or b < 0:
                raise ValueError(f"Unsupported division in range expression: {expr!r}")
            return a // b
        raise ValueError(f"Unsupported range expression: {expr!r}")

    return ev(tree)


def read_ports(verilog_path, module=TOP):
    """Return (params, ports) of an ANSI-style module header; ports keep declaration order."""
    text = strip_comments(Path(verilog_path).read_text(encoding="utf-8"))
    m = re.search(r"\bmodule\s+" + re.escape(module) + r"\s*(#\s*\((?P<params>[^()]*)\))?\s*\((?P<ports>[^()]*)\)\s*;", text)
    if not m:
        raise ValueError(f"ANSI module header not found: {module} in {verilog_path}")
    params = {}
    for pm in re.finditer(r"parameter\s+(?:integer\s+)?(?:\[[^\]]*\]\s*)?(\w+)\s*=\s*([^,]+)", m.group("params") or ""):
        params[pm.group(1)] = eval_width_expr(pm.group(2), params)
    ports, seen = [], set()
    direction, msb, lsb = None, 0, 0
    for item in (s.strip() for s in m.group("ports").split(",")):
        pm = re.fullmatch(r"(?:(input|output|inout)\s+)?(?:(?:wire|reg)\s+)?(?:signed\s+)?"
                          r"(?:\[\s*([^:\]]+?)\s*:\s*([^\]]+?)\s*\]\s*)?([A-Za-z_]\w*)", item)
        if not pm:
            raise ValueError(f"Unsupported or duplicate port: {item!r}")
        if pm.group(1):
            direction = pm.group(1)
            msb, lsb = (eval_width_expr(pm.group(2), params), eval_width_expr(pm.group(3), params)) if pm.group(2) else (0, 0)
        elif pm.group(2):
            raise ValueError(f"Unsupported or duplicate port: {item!r}")
        name = pm.group(4)
        if direction is None or direction == "inout" or name in seen or lsb != 0 or msb < 0:
            raise ValueError(f"Unsupported or duplicate port: {item!r}")
        seen.add(name)
        is_bus = pm.group(2) is not None or (not pm.group(1) and ports and ports[-1]["bus"])
        ports.append({"name": name, "direction": direction, "msb": msb, "lsb": lsb,
                      "width": msb - lsb + 1, "bus": bool(is_bus)})
    return params, ports


def port_bits(port):
    if not port["bus"]:
        return [port["name"]]
    return [f"{port['name']}[{i}]" for i in range(port["lsb"], port["msb"] + 1)]


def port_pattern(port):
    return f"{port['name']}[*]" if port["bus"] else port["name"]


def classify(ports):
    names = {p["name"] for p in ports}
    for required in (CLOCK_PORT, *INACTIVE_INPUTS):
        if required not in names:
            raise ValueError(f"Required port missing from {TOP}: {required}")
    inputs = [p for p in ports if p["direction"] == "input" and p["name"] != CLOCK_PORT]
    outputs = [p for p in ports if p["direction"] == "output"]
    if not outputs:
        raise ValueError(f"{TOP} has no outputs")
    virtual = [b for p in ports if p["name"] != CLOCK_PORT for b in port_bits(p)]
    toggle = [b for p in inputs if p["name"] not in INACTIVE_INPUTS for b in port_bits(p)]
    inactive = [b for p in inputs if p["name"] in INACTIVE_INPUTS for b in port_bits(p)]
    return {"inputs": inputs, "outputs": outputs, "virtual": virtual, "toggle": toggle, "inactive": inactive}


def read_filelist(path=FILELIST):
    files = []
    design = Path(path).resolve().parents[2]
    for line in Path(path).read_text(encoding="utf-8").splitlines():
        line = line.split("#", 1)[0].split("//", 1)[0].strip()
        if line:
            p = (design / line).resolve()
            if not p.is_file():
                raise ValueError(f"Filelist entry missing: {line}")
            files.append(p)
    if not files or len({f.name for f in files}) != len(files):
        raise ValueError(f"Empty filelist or duplicate basenames: {path}")
    return files


def module_closure(files, top=TOP):
    """Split filelist entries into (closure, excluded), both in filelist order.

    closure holds the file defining `top` and every file defining a module it instantiates,
    transitively; excluded holds the rest (e.g. the supplemental command_corelet.v, which is a
    separate top). An instantiation is a known module name followed by `#(` or by an instance
    name and `(`. Closure files must not use `include: the package has no include search path.
    """
    defs, bodies = {}, {}
    for f in files:
        text = strip_comments(Path(f).read_text(encoding="utf-8"))
        for m in re.finditer(r"\bmodule\s+([A-Za-z_]\w*)(.*?)\bendmodule\b", text, flags=re.S):
            if m.group(1) in defs:
                raise ValueError(f"Module defined twice in filelist: {m.group(1)}")
            defs[m.group(1)] = f
            bodies[m.group(1)] = m.group(2)
    if top not in defs:
        raise ValueError(f"Top module {top} is not defined by any filelist entry")
    inst = re.compile(r"\b(" + "|".join(re.escape(n) for n in sorted(defs)) + r")\b\s*"
                      r"(?:#\s*\(|[A-Za-z_]\w*\s*(?:\[[^\]]*\]\s*)?\()")
    used, stack = set(), [top]
    while stack:
        mod = stack.pop()
        if mod not in used:
            used.add(mod)
            stack.extend(m.group(1) for m in inst.finditer(bodies[mod]))
    needed = {defs[m] for m in used}
    closure = [f for f in files if f in needed]
    excluded = [f for f in files if f not in needed]
    for f in closure:
        if re.search(r"`include\b", strip_comments(Path(f).read_text(encoding="utf-8"))):
            raise ValueError(f"`include in a Quartus RTL closure file is unsupported: {Path(f).name}")
    return closure, excluded


def repo_path(p):
    p = Path(p).resolve()
    try:
        return str(p.relative_to(integration.PROJECT_ROOT)).replace("\\", "/")
    except ValueError:
        return p.name


def validate_compile_tcl(text):
    parts = re.findall(r"^\s*set part (\S+)\s*$", text, flags=re.M)
    if parts != [PART]:
        raise ValueError(f"Fixed target part must be exactly {PART}; found {parts}")
    if r"19\.1" not in text or "Required Quartus Prime 19.1" not in text:
        raise ValueError("Quartus 19.1 version gate missing from compile.tcl")
    if "Cyclone IV GX" not in text:
        raise ValueError("Family check for Cyclone IV GX missing from compile.tcl")
    threads = re.findall(r"NUM_PARALLEL_PROCESSORS\s+(\S+)", text)
    if not threads or any(not t.isdigit() or int(t) > MAX_THREADS for t in threads):
        raise ValueError(f"NUM_PARALLEL_PROCESSORS must be set and <= {MAX_THREADS}; found {threads}")
    if not re.search(r"POWER_TOGGLE_RATE_PERCENTAGE\s+" + TOGGLE_PERCENT + r"\s+-to\s+\$port", text):
        raise ValueError("Per-bit 20% POWER_TOGGLE_RATE_PERCENTAGE loop missing from compile.tcl")
    if re.search(r"-name\s+POWER_\w+\s+\S+\s+-to\s+\S*\[\*\]", text):
        raise ValueError("Wildcard POWER target in compile.tcl (Quartus ignores it, 136017)")
    for needed in ("$course_virtual_ports", "$course_toggle_inputs", "$course_inactive_inputs",
                   "$course_rtl_files", "TIMING_ANALYZER_MULTICORNER_ANALYSIS ON", "FLOW_ENABLE_POWER_ANALYZER ON"):
        if needed not in text:
            raise ValueError(f"compile.tcl missing required setting: {needed}")


def validate_sdc(text):
    if not re.search(r"^create_clock -name " + CLOCK_NAME + r" -period " + re.escape(CLOCK_PERIOD)
                     + r" \[get_ports \{" + CLOCK_PORT + r"\}\]\s*$", text, flags=re.M):
        raise ValueError(f"clock period: expected create_clock {CLOCK_NAME} {CLOCK_PERIOD} ns on {CLOCK_PORT}")
    for kind, token in (("input", "@CORELET_INPUTS@"), ("output", "@CORELET_OUTPUTS@")):
        for bound in ("max", "min"):
            pat = rf"^set_{kind}_delay -clock {CLOCK_NAME} -{bound} [0-9.]+ \[get_ports \{{{token}\}}\]\s*$"
            if not re.search(pat, text, flags=re.M):
                raise ValueError(f"{kind} {bound} delay constraint missing from corelet.sdc")


def tcl_list(items):
    for item in items:
        if not re.fullmatch(r"[A-Za-z_]\w*(\[\d+\])?", item):
            raise ValueError(f"Unsafe port token: {item!r}")
    return "{" + " ".join(items) + "}"


def rtl_list(files):
    names = [f.name for f in files]
    if any(not re.fullmatch(r"\w+\.v", n) for n in names):
        raise ValueError(f"Unsupported RTL file name in filelist: {names}")
    return "{" + " ".join(names) + "}"


def build(rtl_dir=None, quartus_dir=QUARTUS_DIR, constraints_dir=CONSTRAINTS_DIR, filelist=FILELIST):
    """Validate every input and return (closure files, generated text files, summary); no writes.

    rtl_dir (tests only) replaces each filelist entry by the file of the same name in rtl_dir.
    """
    listed = read_filelist(filelist)
    if rtl_dir is not None:
        listed = [Path(rtl_dir) / f.name for f in listed]
    files, excluded = module_closure(listed)
    top_src = [f for f in files if f.name == f"{TOP}.v"]
    if len(top_src) != 1:
        raise ValueError(f"{TOP}.v must appear exactly once in {filelist}")
    params, ports = read_ports(top_src[0])
    cls = classify(ports)
    compile_text = (Path(quartus_dir) / "compile.tcl").read_text(encoding="utf-8")
    reg2reg_text = (Path(quartus_dir) / "reg2reg_sta.tcl").read_text(encoding="utf-8")
    sdc_template = (Path(constraints_dir) / "corelet.sdc").read_text(encoding="utf-8")
    validate_compile_tcl(compile_text)
    validate_sdc(sdc_template)
    sdc = (sdc_template.replace("@CORELET_INPUTS@", " ".join(port_pattern(p) for p in cls["inputs"]))
           .replace("@CORELET_OUTPUTS@", " ".join(port_pattern(p) for p in cls["outputs"])))
    if "@" in sdc:
        raise ValueError("Unfilled placeholder left in corelet.sdc")
    param_pairs = " ".join(f"{k} {v}" for k, v in params.items())
    ports_tcl = "\n".join([
        f"# Generated by fpga/scripts/prepare_course_quartus.py from {top_src[0].name}; do not edit.",
        f"set course_top {TOP}",
        f"set course_parameters {{{param_pairs}}}",
        f"set course_rtl_files {rtl_list(files)}",
        f"# {len(cls['virtual'])} virtual-pin bits (every port bit except {CLOCK_PORT})",
        f"set course_virtual_ports {tcl_list(cls['virtual'])}",
        f"# {len(cls['toggle'])} input bits at {TOGGLE_PERCENT}% toggle rate / 0.5 static probability",
        f"set course_toggle_inputs {tcl_list(cls['toggle'])}",
        f"set course_inactive_inputs {tcl_list(cls['inactive'])}",
        "",
    ])
    summary = {
        "top": TOP, "part": PART, "quartus": "19.1", "clock": {"port": CLOCK_PORT, "name": CLOCK_NAME,
                                                              "period_ns": float(CLOCK_PERIOD)},
        "parameters": params,
        "design_source": json.loads((Path(filelist).resolve().parents[2] / "provenance.json").read_text(encoding="utf-8"))["source"],
        "design_manifest_sha256": hashlib.sha256((Path(filelist).resolve().parents[2] / "provenance.json").read_bytes()).hexdigest(),
        "rtl_closure": [f.name for f in files],
        "rtl_excluded_from_filelist": [repo_path(f) for f in excluded],
        "ports": [{k: p[k] for k in ("name", "direction", "msb", "lsb", "width")} for p in ports],
        "counts": {"virtual_pin_bits": len(cls["virtual"]), "toggle_20pct_input_bits": len(cls["toggle"]),
                   "inactive_input_bits": len(cls["inactive"]),
                   "output_bits": sum(p["width"] for p in cls["outputs"])},
        "toggle_rate_semantics": "POWER_TOGGLE_RATE_PERCENTAGE 20 per input bit = 0.2 transitions per "
                                 "corelet_clk period; static probability 0.5; reset 0/0; clk from SDC",
    }
    generated = {"compile.tcl": compile_text, "corelet.sdc": sdc, "ports.tcl": ports_tcl,
                 "reg2reg_sta.tcl": reg2reg_text}
    return files, generated, summary


def git_head():
    # Read-only provenance query: never take the optional index lock (git status refreshes it).
    env = dict(os.environ, GIT_OPTIONAL_LOCKS="0")
    try:
        out = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, universal_newlines=True, check=True,
                             env=env).stdout.strip()
        dirty = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"], stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, universal_newlines=True, env=env).stdout
        return {"head": out, "dirty": bool(dirty.strip())}
    except (OSError, subprocess.CalledProcessError):
        return {"head": None, "dirty": None}


def write_package(out_dir, files, generated, summary):
    out_dir = Path(out_dir)
    if out_dir.exists():
        raise ValueError(f"Refusing to reuse output directory: {out_dir}")
    (out_dir / "rtl").mkdir(parents=True)
    for f in files:
        shutil.copy2(f, out_dir / "rtl" / f.name)
    for name, text in generated.items():
        (out_dir / name).write_text(text, encoding="utf-8", newline="\n")
    hashes = {str(p.relative_to(out_dir)).replace("\\", "/"): hashlib.sha256(p.read_bytes()).hexdigest()
              for p in sorted(out_dir.rglob("*")) if p.is_file()}
    manifest = dict(summary, created_utc=dt.datetime.now(dt.timezone.utc).isoformat(),
                    git=git_head(), sha256=hashes,
                    rtl_sources={f.name: repo_path(f) for f in files})
    (out_dir / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--out-root", type=Path, default=OUT_ROOT)
    ap.add_argument("--design", choices=("team_baseline", "output_stationary", "differential"),
                    default="team_baseline", help="integrated corelet design under Part2_RTL/designs")
    ap.add_argument("--check-only", action="store_true", help="validate inputs, write nothing")
    args = ap.parse_args(argv)
    try:
        files, generated, summary = build(filelist=integration.design_root(args.design) / "hardware/filelists/corelet.f")
    except ValueError as exc:
        print(f"PREPARE_FAIL {exc}")
        return 1
    c = summary["counts"]
    print(f"PREPARE_INPUTS_OK top={TOP} part={PART} rtl={len(files)} virtual={c['virtual_pin_bits']} "
          f"toggle20={c['toggle_20pct_input_bits']} inactive={c['inactive_input_bits']}")
    print(f"PREPARE_RTL_CLOSURE {' '.join(summary['rtl_closure'])}")
    if summary["rtl_excluded_from_filelist"]:
        print(f"PREPARE_RTL_EXCLUDED {' '.join(summary['rtl_excluded_from_filelist'])} (not instantiated by {TOP})")
    if args.check_only:
        return 0
    run_id = dt.datetime.now(dt.timezone.utc).strftime("run-%Y%m%dT%H%M%SZ-") + uuid.uuid4().hex[:6]
    out = args.out_root / run_id
    write_package(out, files, generated, summary)
    print(f"PREPARE_PACKAGE {out}")
    print("Next (inside the package): quartus_sh -t compile.tcl   [Quartus Prime 19.1]")
    return 0


if __name__ == "__main__":
    sys.exit(main())
