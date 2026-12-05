"""Build the AX7020 core self-test bitstream with Vivado 2018.3 (batch, non-project).

Generates the ROM images (base or corrupt), writes the source list (core
instantiation closure + rtl/ax_*.v + board top), runs build.tcl, copies the
reports to evidence/<tag>/ and writes summary.json. Exit 0 only when the
requested mode finished, every $readmemb file was read, and (full mode) setup
and hold timing are met and the bitstream + .ltx exist. Bitstreams, checkpoints
and ROM images stay in the git-ignored work/<tag>/.
"""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import common as c  # noqa: E402

# Vivado 2018.3 fails dbg_hub generation when its temp path under
# <work>/.Xil/... exceeds 146 characters; keep the work path at or below this.
MAX_WORK_PATH = 112
MEM_FILES = ("xin.mem", "aad.mem", "gold.mem", "slots.mem")
REPORTS = ("synth_utilization.rpt", "synth_utilization_hier.rpt", "route_utilization.rpt",
           "route_utilization_hier.rpt", "route_timing_summary.rpt", "route_clock_utilization.rpt",
           "route_status.rpt", "route_drc.rpt", "route_power.rpt", "route_clocks.rpt", "metrics.txt")


def util(rpt):
    text = rpt.read_text(encoding="utf-8", errors="replace") if rpt.exists() else ""
    out = {}
    for key, pat in {"slice_luts": r"\| Slice LUTs\*?\s*\|\s*(\d+)", "lut_as_memory": r"\|\s+LUT as Memory\s*\|\s*(\d+)",
                     "slice_registers": r"\| Slice Registers\s*\|\s*(\d+)",
                     "block_ram_tile": r"\| Block RAM Tile\s*\|\s*([\d.]+)",
                     "ramb36": r"\|\s+RAMB36/FIFO\*?\s*\|\s*(\d+)", "ramb18": r"\|\s+RAMB18\s*\|\s*(\d+)",
                     "dsps": r"\| DSPs\s*\|\s*(\d+)"}.items():
        m = re.search(pat, text)
        out[key] = m.group(1) if m else None
    return out


def power(rpt):
    text = rpt.read_text(encoding="utf-8", errors="replace") if rpt.exists() else ""
    out = {}
    for key, pat in {"total_on_chip_w": r"Total On-Chip Power \(W\)\s*\|\s*([\d.]+)",
                     "dynamic_w": r"Dynamic \(W\)\s*\|\s*([\d.]+)",
                     "device_static_w": r"Device Static \(W\)\s*\|\s*([\d.]+)",
                     "confidence": r"Confidence Level\s*\|\s*(\w+)"}.items():
        m = re.search(pat, text)
        out[key] = m.group(1) if m else None
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clk-div", type=int, default=20, help="MMCM divide of the 1000 MHz VCO: 20=50 MHz, 10=100 MHz")
    ap.add_argument("--variant", choices=("base", "corrupt"), default="base")
    ap.add_argument("--mode", choices=("synth", "full"), default="full")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", required=True, help="short build tag (work path limit)")
    ap.add_argument("--trained", action="store_true",
                    help="add the real trained Part 4 case as slot 7 (see prep_trained.py)")
    args = ap.parse_args()

    mhz = 1000 // args.clk_div
    tag = args.tag
    work = c.WORK / tag
    ev = c.EVIDENCE / tag
    if work.exists() or ev.exists():
        sys.exit(f"tag {tag} already used; pick a new --tag")
    if len(c.ascii_path(work)) > MAX_WORK_PATH:
        sys.exit(f"work path longer than {MAX_WORK_PATH} characters; use a shorter --tag: {work}")
    out = work / "vivado"
    mem = work / "mem"
    work.mkdir(parents=True)
    vectors, trained = c.DESIGN_ROOT / c.VECTOR_DIR, None
    if args.trained:
        import prep_trained  # noqa: E402
        vectors, trained = prep_trained.build_vector_dir(work / "vectors")
    cmd = [sys.executable, "-B", "-I", c.AX / "scripts/gen_mem.py", "--vector-dir", vectors, "--out", mem]
    if args.variant == "corrupt":
        cmd.append("--corrupt")
    if c.run(cmd, ev / "gen_mem.log")[0]:
        sys.exit("gen_mem failed")
    shutil.copy2(mem / "mem_manifest.json", ev / "mem_manifest.json")
    manifest = json.loads((mem / "mem_manifest.json").read_text(encoding="utf-8"))

    srcs = c.CORE_RTL + c.AX_RTL + c.BOARD_RTL
    patched, sram_fix = c.patch_srams(work / "rtl_fix")
    (work / "sources.txt").write_text("".join(c.ascii_path(p) + "\n" for p in c.source_paths(srcs, patched)),
                                      encoding="ascii")
    # BUILD_ID (VIO probe_in9): A1 | variant (00 base, C0 corrupt) | core clock in MHz (hex)
    # A1 | variant (00 base, C0 corrupt; +08 with the trained case) | core clock in MHz (hex)
    build_id = f"A1{(0xC0 if args.variant == 'corrupt' else 0) | (0x08 if args.trained else 0):02X}{mhz:04X}"
    vivado = c.tool(args.vivado_bin, "vivado.bat")
    t0 = time.time()
    code, text = c.run([vivado, "-mode", "batch", "-notrace", "-nojournal", "-log", work / "vivado.log",
                        "-source", c.ascii_path(c.AX / "scripts/build.tcl"), "-tclargs",
                        c.ascii_path(out), c.ascii_path(work / "sources.txt"), c.ascii_path(c.ROOT / c.XDC),
                        c.ascii_path(mem) + "/", str(args.clk_div), build_id, args.mode],
                       work / "vivado_console.log", cwd=work)
    elapsed = time.time() - t0
    for name in REPORTS:
        if (out / name).exists():
            shutil.copy2(out / name, ev / name)
    # Small message digest instead of the full console log (which stays in work/).
    keep = re.compile(r"^(CRITICAL WARNING|WARNING|ERROR|AX_|INFO: \[Synth 8-3876\])")
    (ev / "vivado_messages.txt").write_text("".join(l + "\n" for l in text.splitlines() if keep.match(l)),
                                            encoding="utf-8")
    metrics = {}
    if (out / "metrics.txt").exists():
        metrics = dict(l.split("=", 1) for l in (out / "metrics.txt").read_text().splitlines() if "=" in l)
    # Vivado reports "$readmem data file '...' is read successfully" per ROM file
    # and CRITICAL WARNING [Synth 8-4445] for a file it cannot open.
    readmem_fail = re.findall(r"\[Synth 8-4445\][^\r\n]*", text)
    readmem = sorted(set(re.findall(r"\$readmem data file '([^']+)' is read successfully", text)))
    errors = []
    if code:
        errors.append(f"vivado exit {code}")
    if "AX_BUILD_DONE" not in text:
        errors.append("no AX_BUILD_DONE marker")
    want = sorted(c.ascii_path(mem / n) for n in MEM_FILES)
    if readmem_fail or readmem != want:
        errors.append(f"ROM init problem: read {readmem}, failures {readmem_fail[:2]}")
    artifacts = {}
    if args.mode == "full":
        if metrics.get("timing_met") != "1":
            errors.append(f"timing not met: setup {metrics.get('setup_wns_ns')} hold {metrics.get('hold_wns_ns')}")
        for name in ("ax_board_top.bit", "ax_board_top.ltx"):
            p = out / name
            if p.exists():
                artifacts[name] = {"path": c.rel(p), "sha256": c.sha256(p), "bytes": p.stat().st_size}
            elif metrics.get("timing_met") == "1":
                errors.append(f"missing {name}")
    counts = {k: len(re.findall(rf"^{k}", text, re.M)) for k in ("CRITICAL WARNING", "WARNING", "ERROR")}
    summary = {"tag": tag, "variant": args.variant, "clk_div": args.clk_div, "core_clock_mhz": mhz,
               "build_id": build_id, "mode": args.mode, "cases": [x["name"] for x in manifest["cases"]],
               "corrupt": manifest["corrupt"], "trained": trained, "sources": srcs, "sram_fix": sram_fix,
               "source_sha256": {s: c.sha256(c.resolve_source(s)) for s in srcs + [c.XDC, f"{c.AX_REL}/scripts/build.tcl"]},
               "mem_sha256": manifest["mem_sha256"], "elapsed_s": round(elapsed, 1), "metrics": metrics,
               "power_vectorless": power(out / "route_power.rpt"),
               "synth_utilization": util(out / "synth_utilization.rpt"),
               "route_utilization": util(out / "route_utilization.rpt"), "message_counts": counts,
               "readmem_files": [Path(p).name for p in readmem], "readmem_failures": readmem_fail,
               "artifacts": artifacts, "errors": errors, "ok": not errors}
    (ev / "summary.json").write_text(json.dumps(summary, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("tag", "metrics", "power_vectorless", "route_utilization",
                                                "message_counts", "errors")}, indent=1))
    print(f"AX_BUILD_{'OK' if not errors else 'FAIL'} tag={tag} elapsed_s={summary['elapsed_s']}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
