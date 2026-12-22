"""Batch-one features.30, sample 0. Measure FP32 operations on exact integer codes.

Run with a CUDA-enabled PyTorch installation, for example
python -B Part3_Verification/multicore/bench_host.py --tag host-f30-v1 --threads 1,2,4,8,20
"""
import argparse
import csv
from datetime import datetime, timezone
import hashlib
import json
import math
import os
from pathlib import Path
import platform
import re
import statistics
import subprocess
import sys
from time import perf_counter_ns

HERE = Path(__file__).resolve().parent
VECTORS = HERE / "vectors/features30_sample0"
if __name__ == "__main__":
    sys.path.insert(0, str(HERE.parents[1]))
from Part3_Verification.model.course_integer import read_hex_words, unpack_lanes


def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_fixture(directory=VECTORS):
    import torch
    meta = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    if (meta["layer"], meta["sample"]["sample"], meta["weight_oihw"]) != ("features.30", 0, [512, 8, 3, 3]):
        raise ValueError("Unexpected fixture")
    tensors = {}
    for name, bits, count in (("input", 4, 36), ("weight", 4, 4608), ("raw", 32, 1024), ("relu", 32, 1024)):
        path = directory / (name + ".hex")
        if digest(path) != meta["files"][path.name]["sha256"]:
            raise ValueError(f"Corrupt {path.name}")
        words = read_hex_words(path, word_bits=8 * bits, count=count)
        rows = [unpack_lanes(x, bits, signed=name != "input") for x in words]
        tensors[name] = torch.tensor(rows, dtype=torch.float32)
    padded = tensors["input"].reshape(6, 6, 8)
    x = padded[1:5, 1:5]
    if padded.count_nonzero() != x.count_nonzero():
        raise ValueError("Nonzero padding")
    x = x.permute(2, 0, 1).unsqueeze(0).contiguous()
    w = tensors["weight"].reshape(64, 3, 3, 8, 8).permute(0, 3, 4, 1, 2).reshape(512, 8, 3, 3)
    gold = tuple(tensors[s].reshape(64, 4, 4, 8).permute(0, 3, 1, 2).reshape(1, 512, 4, 4)
                 for s in ("raw", "relu"))
    return x, w, gold, meta["files"]


def check(outputs, gold):
    for stage, actual, expected in zip(("raw", "relu"), outputs, gold, strict=True):
        if actual.shape != expected.shape or not actual.cpu().equal(expected):
            raise ValueError(f"Incorrect {stage} output")


def stats(samples):
    if not samples or any(v <= 0 or not math.isfinite(v) for v in samples):
        raise ValueError("Expected positive, finite durations")
    return dict(n=len(samples), median_us=statistics.median(samples),
                p95_us=sorted(samples)[math.ceil(.95 * len(samples)) - 1])


def thread_list(value):
    if not re.fullmatch(r"[1-9][0-9]*(?:,[1-9][0-9]*)*", value):
        raise argparse.ArgumentTypeError("Use comma-separated positive thread counts")
    return list(dict.fromkeys(map(int, value.split(","))))


def cpu_name():
    if sys.platform == "win32":
        import winreg
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as key:
            return winreg.QueryValueEx(key, "ProcessorNameString")[0].strip()
    return platform.processor() or platform.machine()


def driver_version():
    try:
        return subprocess.check_output(["nvidia-smi", "--query-gpu=driver_version", "--format=csv,noheader"],
                                       text=True, timeout=5).splitlines()[0].strip()
    except (OSError, subprocess.SubprocessError, IndexError):
        return None


def wall(fn, count, sync):
    values = []
    for _ in range(count):
        start = perf_counter_ns()
        fn()
        if sync:
            sync()
        values.append((perf_counter_ns() - start) / 1000)
    return values


def events(fn, count, calls):
    """Per-call stream times from groups of independent batch-one inferences."""
    import torch
    pairs = [(torch.cuda.Event(enable_timing=True), torch.cuda.Event(enable_timing=True)) for _ in range(count)]
    for start, end in pairs:
        start.record()
        end.record()
    torch.cuda.synchronize()
    for start, end in pairs:
        start.record()
        fn()
        end.record()
    torch.cuda.synchronize()
    return [a.elapsed_time(b) * 1000 / calls for a, b in pairs]


def grouped(fn, calls):
    def forward():
        for _ in range(calls):
            result = fn()
        return result
    return forward


def capture(fn):
    """Capture after warmup, keeping input and output storage alive for replay."""
    import torch
    stream = torch.cuda.Stream()
    stream.wait_stream(torch.cuda.current_stream())
    with torch.cuda.stream(stream):
        for _ in range(5):
            fn()
    torch.cuda.current_stream().wait_stream(stream)
    graph = torch.cuda.CUDAGraph()
    with torch.cuda.graph(graph, stream=stream):
        captured = fn()

    def replay():
        graph.replay()
        return captured

    return replay


def run(args):
    import torch
    import torch.nn.functional as F
    if not torch.cuda.is_available():
        raise RuntimeError("Use CUDA-enabled PyTorch with an available NVIDIA GPU")
    if hasattr(torch.backends.cuda.matmul, "fp32_precision"):
        torch.backends.cuda.matmul.fp32_precision = "ieee"
        torch.backends.cudnn.conv.fp32_precision = "ieee"
        torch.backends.mkldnn.conv.fp32_precision = "ieee"
    else:
        torch.backends.cuda.matmul.allow_tf32 = torch.backends.cudnn.allow_tf32 = False
    torch.backends.cudnn.benchmark = True
    default_threads = torch.get_num_threads()
    if args.threads is None:
        args.threads = list(dict.fromkeys((1, 2, 4, 8, default_threads)))
    x, w, gold, files = load_fixture()
    runs = []
    info = dict(utc=datetime.now(timezone.utc).isoformat(), files=files, script_sha256=digest(Path(__file__)),
                manifest_sha256=digest(VECTORS / "manifest.json"), args=vars(args), runs=runs,
                system=dict(cpu=cpu_name(), logical_cpus=os.cpu_count(), default_threads=default_threads,
                            torch=torch.__version__, python=platform.python_version(), os=platform.platform(),
                            gpu=torch.cuda.get_device_name(), driver=driver_version(), cuda=torch.version.cuda,
                            cudnn=torch.backends.cudnn.version(), cudnn_benchmark=True, tf32=False,
                            mkldnn=torch.backends.mkldnn.enabled),
                workload="Batch 1, FP32 integer codes, 8x4x4 -> 512x4x4, conv2d 3x3 pad 1 no bias + ReLU. "
                         "No native INT4, BatchNorm, scaling, packing or layout conversion in timer.",
                timing="Inference mode. Wall times include one Python dispatch and CUDA sync on GPU. "
                       "Events report amortized stream time for event_group consecutive batch-1 calls, "
                       "including stream gaps. Eager queues individual calls. Graph captures the group in one replay. "
                       "Event times represent throughput, not isolated response latency. "
                       "Transfers use pinned, preallocated buffers, copying input and returning ReLU only. "
                       "Full transfer also copies weights. Resident runs omit transfers. p95 uses nearest rank.")

    def measure(fn, device, layout, metric, threads=None, implementation="eager", poison=()):
        sync = torch.cuda.synchronize if device == "cuda" else None
        calls = args.event_group if metric == "resident_event" else 1
        if calls > 1:
            fn = grouped(fn, calls)
        if implementation == "cuda_graph":
            fn = capture(fn)
        if sync:
            sync()
        # Prevent warmup results masking a missing transfer in the first check.
        for destination in poison:
            destination.fill_(float("nan"))
        outputs = fn()
        if sync:
            sync()
        check(outputs, gold)
        for _ in range(args.warmup):
            fn()
        if sync:
            sync()
        samples = []
        for _ in range(args.repeats):
            if metric == "resident_event":
                samples.extend(events(fn, args.samples, calls))
            else:
                samples.extend(wall(fn, args.samples, sync))
        outputs = fn()
        if sync:
            sync()
        check(outputs, gold)
        h2d = (x.nbytes if metric in ("io_wall", "full_transfer_wall") else 0)
        if metric == "full_transfer_wall":
            h2d += w.nbytes
        row = dict(device=device, layout=layout, threads=threads, implementation=implementation,
                   h2d_bytes=h2d, d2h_bytes=gold[1].nbytes if h2d else 0,
                   metric=metric, calls_per_sample=calls, **stats(samples),
                   raw_lanes=gold[0].numel(), relu_lanes=gold[1].numel(), mismatches=0)
        print(device, layout, threads, implementation, metric, round(row["median_us"], 3), "us", flush=True)
        runs.append({**row, "samples_us": samples})

    layouts = [("nchw", torch.contiguous_format), ("channels_last", torch.channels_last)]
    with torch.inference_mode():
        for threads in args.threads:
            torch.set_num_threads(threads)
            for layout, fmt in layouts:
                a, b = x.contiguous(memory_format=fmt), w.contiguous(memory_format=fmt)

                def cpu():
                    raw = F.conv2d(a, b, padding=1)
                    return raw, raw.relu()

                measure(cpu, "cpu", layout, "resident_wall", threads)
        torch.set_num_threads(default_threads)
        for layout, fmt in layouts:
            hx = x.contiguous(memory_format=fmt).pin_memory()
            hw = w.contiguous(memory_format=fmt).pin_memory()
            hy = torch.empty_like(gold[1], memory_format=fmt, pin_memory=True)
            dx, dw = hx.cuda(), hw.cuda()

            def gpu():
                raw = F.conv2d(dx, dw, padding=1)
                return raw, raw.relu()

            def transfer(full):
                dx.copy_(hx, non_blocking=True)
                if full:
                    dw.copy_(hw, non_blocking=True)
                raw, relu = gpu()
                hy.copy_(relu, non_blocking=True)
                return raw, hy

            for impl in ("eager", "cuda_graph"):
                for metric, fn, poison in (("resident_wall", gpu, ()), ("resident_event", gpu, ()),
                                           ("io_wall", lambda: transfer(False), (hy, dx)),
                                           ("full_transfer_wall", lambda: transfer(True), (hy, dx, dw))):
                    measure(fn, "cuda", layout, metric, implementation=impl, poison=poison)
    info["finished_utc"] = datetime.now(timezone.utc).isoformat()
    return info


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--tag", default=datetime.now(timezone.utc).strftime("host-f30-%Y%m%d-%H%M%S"))
    p.add_argument("--warmup", type=int, default=100)
    p.add_argument("--samples", type=int, default=100)
    p.add_argument("--repeats", type=int, default=5)
    p.add_argument("--threads", type=thread_list, help="CPU thread counts, default 1,2,4,8 and PyTorch default")
    p.add_argument("--event-group", type=int, default=64,
                   help="Consecutive batch-one forwards per CUDA event interval")
    args = p.parse_args()
    if (not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,56}", args.tag) or
            min(args.warmup, args.samples, args.repeats, args.event_group) < 1):
        p.error("Use a simple tag and positive sample counts")
    out = HERE / "results" / args.tag
    if any((out / name).exists() for name in ("summary.json", "summary.csv")):
        p.error("Choose an unused tag")
    data = run(args)
    out.mkdir(parents=True, exist_ok=True)
    with (out / "summary.json").open("x", encoding="utf-8") as fp:
        fp.write(json.dumps(data, indent=2, allow_nan=False) + "\n")
    with (out / "summary.csv").open("x", newline="", encoding="utf-8") as fp:
        fields = [k for k in data["runs"][0] if k != "samples_us"]
        writer = csv.DictWriter(fp, fieldnames=fields, extrasaction="ignore")
        writer.writeheader()
        writer.writerows(data["runs"])


if __name__ == "__main__":
    main()
