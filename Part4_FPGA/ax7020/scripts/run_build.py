"""Build the Alpha3 AX7020 bitstream with Vivado 2018.3 (batch, non-project).

Generates the ROM images (base or corrupt), writes the source list (core filelist
+ Alpha3 RTL + board top), runs build.tcl, copies reports/logs to
evidence/<tag>/ and writes summary.json. Exit 0 only when the requested mode
finished, every $readmemb file was read, and (full mode) timing is met and the
bitstream + .ltx exist. Large outputs (.bit/.ltx/.dcp) stay in work/<tag>/.
"""
import argparse
import json
import re
import shutil
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import a3_common as c  # noqa: E402


def util(rpt):
    text = rpt.read_text(encoding="utf-8", errors="replace") if rpt.exists() else ""
    out = {}
    for key, pat in {"slice_luts": r"\| Slice LUTs\*?\s*\|\s*(\d+)", "lut_as_memory": r"\|\s+LUT as Memory\s*\|\s*(\d+)",
                     "slice_registers": r"\| Slice Registers\s*\|\s*(\d+)", "block_ram_tile": r"\| Block RAM Tile\s*\|\s*([\d.]+)",
                     "ramb36": r"\|\s+RAMB36/FIFO\*?\s*\|\s*(\d+)", "ramb18": r"\|\s+RAMB18\s*\|\s*(\d+)",
                     "dsps": r"\| DSPs\s*\|\s*(\d+)"}.items():
        m = re.search(pat, text)
        out[key] = m.group(1) if m else None
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--clk-div", type=int, default=20, help="MMCM divide of 1000 MHz VCO: 20=50 MHz, 10=100 MHz")
    ap.add_argument("--variant", choices=("base", "corrupt"), default="base")
    ap.add_argument("--core-filelist", default=c.DEFAULT_CORE_FILELIST)
    ap.add_argument("--mode", choices=("synth", "full"), default="full")
    ap.add_argument("--vivado-bin", default=r"F:\Vivado\Vivado\2018.3\bin")
    ap.add_argument("--tag", default=None)
    ap.add_argument("--resummarize", action="store_true", help="re-gate an existing work/<tag> without building")
    ap.add_argument("--check-only", action="store_true", help="Check source, ROM-input, constraint and Tcl paths without invoking Vivado or writing build outputs")
    args = ap.parse_args()

    if args.clk_div <= 0:
        ap.error("--clk-div must be positive")
    if args.check_only:
        if args.resummarize:
            ap.error("--check-only and --resummarize cannot be combined")
        from gen_mem import DEFAULT_VECTORS, SAMPLES
        srcs = c.read_filelist(args.core_filelist) + c.A3_RTL + c.BOARD_RTL
        if len(srcs) != len(set(srcs)):
            ap.error("source filelist contains duplicates")
        inputs = [c.ROOT / s for s in srcs] + [c.ROOT / args.core_filelist,
                  c.A3 / "constraints/ax7020_a3.xdc", c.A3 / "scripts/build.tcl"]
        inputs += [DEFAULT_VECTORS / sample / "v2026" / f"{name}.txt" for sample in SAMPLES
                   for name in ("input", "weight", "acc_address", "psum", "psum_acc", "psum_kij")]
        for path in inputs:
            if not path.is_file():
                ap.error(f"missing build input: {path}")
            c.ascii_path(path)
        print(json.dumps({"status": "A3_BUILD_INPUTS_OK", "synthesis": "not_run", "sources": srcs,
                          "sha256": {p.relative_to(c.ROOT).as_posix(): c.sha256(p) for p in inputs}}, indent=2))
        return

    mhz = 1000 // args.clk_div
    tag = args.tag or time.strftime(f"build-%Y%m%dT%H%M%S-{args.variant}-{mhz}mhz")
    work = c.WORK / tag
    ev = c.EVIDENCE / tag
    if work.exists() != args.resummarize:
        sys.exit(f"{work} {'exists' if work.exists() else 'missing'}; use a new --tag (or --resummarize an old one)")
    out = work / "vivado"
    mem = work / "mem"
    # dbg_hub generation fails when <work>/.Xil/Vivado-<pid>-<host>/... exceeds
    # 146 characters (seen at a 119-character work path); keep a margin.
    if not args.resummarize and len(c.ascii_path(work)) > 112:
        sys.exit(f"work path too long for Vivado 2018.3 debug-core generation; use a shorter --tag: {work}")
    if not args.resummarize:
        work.mkdir(parents=True)
        cmd = [sys.executable, "-I", str(c.A3 / "scripts/gen_mem.py"), "--out", str(mem)]
        if args.variant == "corrupt":
            cmd.append("--corrupt")
        if c.run(cmd, ev / "gen_mem.log")[0]:
            sys.exit("gen_mem failed")
    srcs = c.read_filelist(args.core_filelist) + c.A3_RTL + c.BOARD_RTL
    (work / "sources.txt").write_text("".join(c.ascii_path(c.ROOT / s) + "\n" for s in srcs), encoding="ascii")
    # BUILD_ID (VIO probe_in7): A3 | variant (00 base, C0 corrupt) | core clock MHz (hex)
    build_id = f"A3{'C' if args.variant == 'corrupt' else '0'}0{mhz:04X}"
    vivado = c.tool(args.vivado_bin, "vivado.bat")
    t0 = time.time()
    if args.resummarize:
        text = (ev / "vivado_console.log").read_text(encoding="utf-8", errors="replace")
        code = int(re.search(r"EXIT_CODE: (-?\d+)", text).group(1))
    else:
        code, text = c.run([vivado, "-mode", "batch", "-notrace", "-nojournal", "-log", work / "vivado.log",
                        "-source", c.ascii_path(c.A3 / "scripts/build.tcl"), "-tclargs",
                        c.ascii_path(out), c.ascii_path(work / "sources.txt"),
                        c.ascii_path(c.A3 / "constraints/ax7020_a3.xdc"), c.ascii_path(mem) + "/",
                            str(args.clk_div), build_id, args.mode], ev / "vivado_console.log", cwd=work)
    elapsed = time.time() - t0
    if args.resummarize:  # keep the measured build time of the original run
        old = ev / "summary.json"
        elapsed = json.loads(old.read_text(encoding="utf-8")).get("elapsed_s") if old.exists() else None
    for p in list(out.glob("*.rpt")) + [out / "metrics.txt", work / "vivado.log", mem / "mem_manifest.json"]:
        if p.exists():
            shutil.copy2(p, ev / p.name)
    metrics = {}
    if (out / "metrics.txt").exists():
        metrics = dict(l.split("=", 1) for l in (out / "metrics.txt").read_text().splitlines() if "=" in l)
    power = {}
    prpt = out / "route_power.rpt"
    if prpt.exists():
        pt = prpt.read_text(errors="replace")
        for key, pat in {"total_on_chip_w": r"Total On-Chip Power \(W\)\s*\|\s*([\d.]+)",
                         "dynamic_w": r"Dynamic \(W\)\s*\|\s*([\d.]+)",
                         "device_static_w": r"Device Static \(W\)\s*\|\s*([\d.]+)",
                         "confidence": r"Confidence Level\s*\|\s*(\w+)"}.items():
            m = re.search(pat, pt)
            power[key] = m.group(1) if m else None
    # Vivado reports "$readmem data file '...' is read successfully" per ROM file and
    # CRITICAL WARNING [Synth 8-4445] for a file it cannot open.
    readmem_fail = re.findall(r"\[Synth 8-4445\][^\r\n]*", text)
    readmem = sorted(set(re.findall(r"\$readmem data file '([^']+)' is read successfully", text)))
    errors = []
    if code:
        errors.append(f"vivado exit {code}")
    if "A3_BUILD_DONE" not in text:
        errors.append("no A3_BUILD_DONE marker")
    want = sorted(c.ascii_path(mem / f"{n}.mem") for n in ("aad", "acc", "fin", "kij", "xin"))
    if readmem_fail or readmem != want:
        errors.append(f"ROM init problem: read {readmem}, failures {readmem_fail[:2]}")
    artifacts = {}
    if args.mode == "full":
        if metrics.get("timing_met") != "1":
            errors.append(f"timing not met: setup {metrics.get('setup_wns_ns')} hold {metrics.get('hold_wns_ns')}")
        for name in ("a3_board_top.bit", "a3_board_top.ltx"):
            p = out / name
            if p.exists():
                artifacts[name] = {"path": str(p.relative_to(c.ROOT)).replace("\\", "/"), "sha256": c.sha256(p),
                                   "bytes": p.stat().st_size}
            elif metrics.get("timing_met") == "1":
                errors.append(f"missing {name}")
    summary = {"tag": tag, "variant": args.variant, "clk_div": args.clk_div,
               "core_clock_mhz": mhz, "build_id": build_id, "mode": args.mode, "core_filelist": args.core_filelist,
               "sources": srcs, "source_sha256": {s: c.sha256(c.ROOT / s) for s in srcs},
               "elapsed_s": round(elapsed, 1) if elapsed else None, "metrics": metrics, "power": power,
               "synth_utilization": util(out / "synth_utilization.rpt"),
               "route_utilization": util(out / "route_utilization.rpt"),
               "readmem_files": readmem, "readmem_failures": readmem_fail, "artifacts": artifacts, "errors": errors, "ok": not errors}
    (ev / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
    print(json.dumps({k: summary[k] for k in ("tag", "metrics", "power", "route_utilization", "synth_utilization",
                                                "errors")}, indent=1))
    print(f"A3_BUILD_{'OK' if not errors else 'FAIL'} tag={tag} elapsed_s={summary['elapsed_s']}")
    sys.exit(0 if not errors else 1)


if __name__ == "__main__":
    main()
