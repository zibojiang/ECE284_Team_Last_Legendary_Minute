"""Run complete captured VGG layers via core public ports and test failures.

Vector preflight and simulator both enforce record/format contracts. Fault runs
call the simulator directly on isolated modified copies to exercise TB failure
paths, rather than counting a hash rejection as an arithmetic mismatch test.
"""

import argparse
from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import shutil
import subprocess
import sys
import uuid

from Part4_Verification.model.course_integer import read_hex_words
from Part4_Verification.model.course_performance import analyze_performance, write_synthetic_case
from Part3_TB.sim_tools import VerificationFailure, locate_tools, run_tool, write_json, read_filelist, git_snapshot

ROOT = Path(__file__).resolve().parents[2]


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def preflight(manifest_path):
    manifest_path = Path(manifest_path).resolve()
    root = manifest_path.parent
    m = json.loads(manifest_path.read_text(encoding="utf-8"))
    if m["schema"] != "course-vgg-vectors-v1":
        raise ValueError("unknown vector schema")
    if m["contract"]["hardware_core_parameter"] != {"ACT_UNSIGNED": 1}:
        raise ValueError("wrong hardware numeric mode")
    if any(m["contract"][field] != expected for field, expected in {"za":0,"zw":0,"bias":None,"padding_integer":0}.items()):
        raise ValueError("unsupported zero-point/bias/padding contract")
    indices = set()
    total_output_values = 0
    strict_results = []
    for s in m["samples"]:
        if s["index"] in indices:
            raise ValueError("duplicate sample")
        indices.add(s["index"])
        directory = (root/s["directory"]).resolve()
        if not directory.is_relative_to(root):
            raise ValueError("sample path outside manifest directory")
        n, c, h, w = s["input_shape"]
        if n != 1 or c != 8 or h*w > 182 or min(h,w) < 1 or s["output_shape"] != [1,8,h,w] or s["weight_shape"] != [8,8,3,3]:
            raise ValueError("shape/capacity contract mismatch")
        if s["output_values"] != 8*h*w:
            raise ValueError("output count metadata mismatch")
        total_output_values += s["output_values"]
        metrics = s["software_error"]
        if metrics["shape_match"] is not True or metrics["shape"] != s["output_shape"]:
            raise ValueError("software comparison shape mismatch")
        maximum, mean = metrics["max_absolute_error"], metrics["mean_absolute_error"]
        if (any(isinstance(value, bool) or not isinstance(value, (int, float))
                or not math.isfinite(value) or value < 0 for value in (maximum, mean))
                or mean > maximum):
            raise ValueError("invalid software error metrics")
        strict = maximum < 1e-5
        if metrics["below_1e_5"] is not strict or metrics["below_1e_3"] is not (maximum < 1e-3):
            raise ValueError("software threshold flags contradict maximum error")
        strict_results.append(strict)
        expected_counts = {"input.txt":(h*w,32),"weight.txt":(72,32),"raw_psum.txt":(h*w,256),"psum.txt":(h*w,256)}
        for name,(count,bits) in expected_counts.items():
            f = s["files"][name]
            if (f["records"], f["word_bits"]) != (count,bits):
                raise ValueError("file count/width metadata mismatch")
            read_hex_words(directory/name, word_bits=bits, count=count)
            if digest(directory/name) != f["sha256"]:
                raise ValueError(f"hash mismatch: {name}")
    if len(indices) < 3:
        raise ValueError("at least three distinct samples required")
    selection = m["model_metadata"]["dataset"]["capture_indices"]
    if len(selection) != len(set(selection)) or indices != set(selection):
        raise ValueError("samples differ from prespecified capture selection")
    if m["total_output_values"] != total_output_values:
        raise ValueError("total output count metadata mismatch")
    if m["software_strict_pass"] is not all(strict_results):
        raise ValueError("overall software flag contradicts per-sample maximum errors")
    return m


def finish_verified_rtl(summary, software_pass):
    """Keep arithmetic diagnosis separate from the complete numeric acceptance."""
    summary["rtl_status"] = "PASS"
    if software_pass:
        summary["status"] = "PASS"
        return 0
    summary.update(status="FAIL", failure={
        "kind": "software_numeric",
        "message": "RTL matched all vectors, but at least one prehook maximum error is not <1e-5"})
    return 1


def check_actual(path, expected, count):
    try:
        got = read_hex_words(path, word_bits=256, count=count)
        want = read_hex_words(expected, word_bits=256, count=count)
    except ValueError as error:
        raise VerificationFailure(str(error), kind="output_format") from error
    if got != want:
        mismatches = [i for i,(a,b) in enumerate(zip(got,want)) if a != b]
        raise VerificationFailure(f"output mismatch records={mismatches}", kind="comparison")
    return count*8


def simulate(run, tools, commands, directory, sample, prefix, *, injection=None, variant="personal_reference"):
    h,w = sample["input_shape"][2:]
    # XSim 2018.3 loses quoting when writing plusargs into its generated Tcl.
    # Stage only the four tiny vector files and use a whitespace-free relative
    # DATA argument. Missing/malformed fault files remain missing/malformed.
    stimulus = run/"stimuli"/hashlib.sha256(prefix.encode("utf-8")).hexdigest()[:16]
    stimulus.mkdir(parents=True, exist_ok=False)
    for name in ("input.txt","weight.txt","raw_psum.txt","psum.txt"):
        if (directory/name).is_file():
            shutil.copyfile(directory/name,stimulus/name)
            if digest(directory/name) != digest(stimulus/name):
                raise VerificationFailure("stimulus staging changed content",kind="source_changed")
    script = run/(prefix+".tcl")
    script.write_text("run all\nquit\n", encoding="ascii")
    argv = [tools["xsim"], "course_vgg_sim", "--tclbatch",script.name,"--log",prefix+".xsim.log",
            "--testplusarg","DATA="+stimulus.relative_to(run).as_posix(),"--testplusarg","PREFIX="+prefix,
            "--testplusarg","HEIGHT="+str(h),"--testplusarg","WIDTH="+str(w)]
    if variant == "optimized_candidate":
        argv += ["--testplusarg", "SKIP_PADDING=1"]
    elif variant != "personal_reference":
        raise ValueError("unsupported experiment variant")
    if injection:
        argv += ["--testplusarg", "INJECT_"+injection.upper()+"=1"]
    output = run_tool(argv,run,prefix+".console.log",120,commands)
    matches = re.findall(r"VGG_TB_PASS raw=(\d+) relu=(\d+) commands=(\d+) cycles=(\d+) compute_window=(\d+)",output)
    if len(matches) != 1:
        raise VerificationFailure("missing unique VGG_TB_PASS", kind="completion")
    raw, relu, count, cycles, window = map(int,matches[0])
    launches = 9*h*w if variant == "personal_reference" else sum(
        0 <= y+dy < h and 0 <= x+dx < w
        for y in range(h) for x in range(w) for dy in (-1,0,1) for dx in (-1,0,1))
    if (raw,relu,count) != (8*h*w,8*h*w,154+5*h*w+4*launches):
        raise VerificationFailure("incorrect output/command counters",kind="completion")
    check_actual(run/(prefix+".raw.txt"),directory/"raw_psum.txt",h*w)
    check_actual(run/(prefix+".actual.txt"),directory/"psum.txt",h*w)
    trace = (run/(prefix+".trace.txt")).read_text(encoding="ascii").splitlines()
    if len(trace) != count:
        raise VerificationFailure("trace count mismatch",kind="completion")
    for i,line in enumerate(trace,1):
        fields = line.split()
        if len(fields)!=7 or any(not field.isdecimal() for field in fields) or int(fields[0])!=i:
            raise VerificationFailure("bad/out-of-order command trace",kind="comparison")
    stages = [{"id":int(s),"commands":int(n),"command_cycles":int(c)} for s,n,c in
              re.findall(r"VGG_STAGE id=(\d+) commands=(\d+) command_cycles=(\d+)",output)]
    performance = analyze_performance(run/(prefix+".trace.txt"),run/(prefix+".events.csv"),h,w,variant=variant)
    return {"index":sample["index"],"variant":variant,"status":"PASS","raw_values":raw,"relu_values":relu,
            "mismatch_count":0,"commands":count,"tb_cycles":cycles,"stages":stages,
            "performance":performance,"simulation_wall_seconds":commands[-1]["elapsed_seconds"],
            "compute_window_cycles_including_raw_verification":window,
            "timing_scope":"10ns functional simulation; verification reads and TB gaps included, not implemented Fmax or production latency"}


def negative_checks(run,tools,commands,source,sample,variant="personal_reference"):
    results=[]
    for label, expected_marker in [("golden","VGG_RELU_MISMATCH"),("truncated","VGG_FILE_SHORT"),
                                    ("missing","VGG_FILE_MISSING"),("malformed","VGG_FILE_FORMAT"),
                                    ("extra","VGG_FILE_LONG"),("x","VGG_UNKNOWN_OUTPUT"),("z","VGG_UNKNOWN_OUTPUT")]:
        directory=run/"negative"/variant/label
        directory.mkdir(parents=True)
        for name in ("input.txt","weight.txt","raw_psum.txt","psum.txt"):
            shutil.copyfile(source/name,directory/name)
        if label=="golden":
            p=directory/"psum.txt"; lines=p.read_text().splitlines()
            lines[0]=f"{int(lines[0],16)^1:064x}"
            p.write_text("\n".join(lines)+"\n",encoding="ascii")
        elif label=="truncated":
            p=directory/"input.txt"; p.write_text("\n".join(p.read_text().splitlines()[:-1])+"\n",encoding="ascii")
        elif label=="missing":
            (directory/"weight.txt").unlink()
        elif label=="malformed":
            p=directory/"input.txt"; p.write_text("g"+p.read_text()[1:],encoding="ascii")
        elif label=="extra":
            with (directory/"psum.txt").open("a",encoding="ascii") as f: f.write("0"*64+"\n")
        prefix="fault-"+variant+"-"+label
        try:
            simulate(run,tools,commands,directory,sample,prefix,injection=label if label in ("x","z") else None,variant=variant)
        except VerificationFailure as error:
            log=(run/(prefix+".console.log")).read_text(encoding="utf-8",errors="replace")
            if expected_marker not in log:
                raise VerificationFailure(f"{label} failed for unrelated reason: {error}",kind="harness") from error
            results.append({"probe":label,"status":"PASS_EXPECTED_FAILURE","marker":expected_marker,
                            "runner_exit_code":error.exit_code,"simulator_native_exit_code":commands[-1].get("returncode")})
        else:
            raise VerificationFailure(f"{label} incorrectly passed",kind="harness")
    return results


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest",required=True,type=Path)
    p.add_argument("--vivado-bin")
    p.add_argument("--check-failure-paths",action="store_true")
    p.add_argument("--check-performance",action="store_true",help="also simulate hand-checkable synthetic 1x1, 2x3, 3x2 layers")
    p.add_argument("--compare-padding-skip",action="store_true",help="A/B identical vectors with optional zero-padding command omission")
    args=p.parse_args(argv)
    run=ROOT/"Part4_Verification/work/vgg_rtl"/("run-"+datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")+"-"+uuid.uuid4().hex[:6])
    run.mkdir(parents=True)
    summary={"status":"RUNNING","rtl_status":"NOT_RUN","directory":str(run),"commands":[],"samples":[],"negative_checks":[],
             "command":[sys.executable,"-m","Part4_Verification.scripts.verify_course_vgg",*(argv if argv is not None else sys.argv[1:])]}
    print(f"Artifacts: {run}",flush=True)
    code=0
    try:
        manifest=preflight(args.manifest)
        summary["manifest_path"]=str(args.manifest.resolve())
        summary["manifest_sha256"]=digest(args.manifest)
        summary["software_strict_pass"]=manifest["software_strict_pass"]
        summary["git"]=git_snapshot(ROOT)
        summary["execution_context"]="team checkout; imported personal reference, freshly compiled here"
        summary["team_candidate"]={"status":"PENDING","reason":"separate teammate implementation not yet provided; imported reference is measured here"}
        summary["optimized_samples"]=[]
        summary["synthetic_samples"]=[]
        sources=read_filelist(ROOT/"Part3_TB/filelists/course_vgg.f", ROOT)
        summary["source_sha256"]={str(s.relative_to(ROOT)):digest(s) for s in sources+[ROOT/"Part3_TB/filelists/course_vgg.f",Path(__file__),ROOT/"Part4_Verification/model/course_integer.py",ROOT/"Part4_Verification/model/course_performance.py",ROOT/"Part3_TB/sim_tools.py"]}
        tools=locate_tools(args.vivado_bin)
        commands=summary["commands"]
        summary["rtl_status"]="RUNNING"
        summary["simulator_version"]=run_tool([tools["xvlog"],"--version"],run,"version.log",30,commands).strip()
        run_tool([tools["xvlog"],"--sv",*sources],run,"compile.log",90,commands)
        run_tool([tools["xelab"],"work.tb_course_vgg","-s","course_vgg_sim","--debug","typical","--mt","off"],run,"elaborate.log",180,commands)
        for sample in manifest["samples"]:
            result=simulate(run,tools,commands,args.manifest.resolve().parent/sample["directory"],sample,sample["directory"])
            summary["samples"].append(result)
            print(f"PASS sample={sample['index']} raw={result['raw_values']} relu={result['relu_values']} mismatch=0",flush=True)
            if args.compare_padding_skip:
                result=simulate(run,tools,commands,args.manifest.resolve().parent/sample["directory"],sample,sample["directory"]+"-optimized",variant="optimized_candidate")
                summary["optimized_samples"].append(result)
                print(f"PASS optimized sample={sample['index']} raw={result['raw_values']} relu={result['relu_values']} mismatch=0",flush=True)
        if args.check_performance:
            for h,w in ((1,1),(2,3),(3,2)):
                directory=run/f"synthetic-{h}x{w}"
                sample=write_synthetic_case(directory,h,w)
                for variant in (["personal_reference","optimized_candidate"] if args.compare_padding_skip else ["personal_reference"]):
                    result=simulate(run,tools,commands,directory,sample,f"synthetic-{h}x{w}-{variant}",variant=variant)
                    result["source"]="synthetic counter/shape regression; not a captured VGG sample"
                    summary["synthetic_samples"].append(result)
                    print(f"PASS synthetic {h}x{w} {variant}",flush=True)
        if args.check_failure_paths:
            first=manifest["samples"][0]
            summary["negative_checks"]=negative_checks(run,tools,commands,args.manifest.resolve().parent/first["directory"],first)
            if args.compare_padding_skip:
                summary["optimized_negative_checks"]=negative_checks(run,tools,commands,args.manifest.resolve().parent/first["directory"],first,"optimized_candidate")
        # Re-run integrity after simulation to reject any mutated vectors.
        preflight(args.manifest)
        if digest(args.manifest)!=summary["manifest_sha256"]:
            raise VerificationFailure("manifest changed during simulation",kind="source_changed")
        code=finish_verified_rtl(summary,manifest["software_strict_pass"])
    except VerificationFailure as error:
        code=error.exit_code
        summary.update(status="FAIL",failure={"kind":error.kind,"message":str(error)})
        if summary["rtl_status"] == "RUNNING": summary["rtl_status"]="FAIL"
        print(f"FAIL {error}",flush=True)
    except (ValueError,KeyError,OSError,TypeError) as error:
        code=2
        summary.update(status="FAIL",failure={"kind":"setup_or_contract","message":str(error)})
        if summary["rtl_status"] == "RUNNING": summary["rtl_status"]="FAIL"
        print(f"FAIL {error}",flush=True)
    if "source_sha256" in summary:
        after={name:digest(ROOT/name) for name in summary["source_sha256"]}
        summary["source_snapshot_stable"]=after==summary["source_sha256"]
        if not summary["source_snapshot_stable"]:
            code=3; summary.update(status="FAIL",rtl_status="FAIL",failure={"kind":"source_changed"})
    summary["returncode"]=code
    write_json(run/"summary.json",summary)
    write_json(ROOT/"Part4_Verification/work/vgg_rtl/latest.json",{"directory":str(run),"status":summary["status"],"returncode":code})
    print(f"{summary['status']} exit={code}; summary={run/'summary.json'}",flush=True)
    return code


if __name__=="__main__":
    raise SystemExit(main())
