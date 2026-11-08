"""Compile only safely extracted archive HDL plus the unchanged current TB."""
from pathlib import Path, PurePosixPath
import hashlib
import json
import shutil
import subprocess
import zipfile

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[3]
DEST = (HERE / "archive_probe").resolve()
ARCHIVE = ROOT / "Part2_RTL/rtl.zip"

DEST.mkdir(exist_ok=True)
extracted = []
with zipfile.ZipFile(ARCHIVE) as archive:
    for member in archive.infolist():
        if member.is_dir() or not member.filename.endswith(".v"):
            continue
        relative = PurePosixPath(member.filename)
        if relative.is_absolute() or ".." in relative.parts or "\\" in member.filename or ":" in member.filename:
            raise ValueError(f"Unsafe archive member: {member.filename}")
        target = DEST.joinpath(*relative.parts).resolve()
        if not target.is_relative_to(DEST):
            raise ValueError(f"Archive member leaves probe directory: {member.filename}")
        if target.exists():
            raise ValueError(f"Refuse to overwrite existing extraction: {target}")
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(archive.read(member))
        extracted.append(target)
command = [shutil.which("iverilog"), "-g2001", "-DCORE_TB_NO_VCD", "-s", "core_tb", "-o", str(DEST / "archive_core_tb.vvp")]
command += [str(path) for path in extracted] + [str(ROOT / "Part3_TB/core_tb.v")]
process = subprocess.run(command, cwd=DEST, capture_output=True, text=True, timeout=60)
output = process.stdout + process.stderr
(HERE / "archive_probe.log").write_text(output, encoding="utf-8")
tracked = subprocess.run(["git", "ls-files", "--error-unmatch", "Part2_RTL/rtl.zip"], cwd=ROOT, capture_output=True, text=True)
ignored = subprocess.run(["git", "check-ignore", "-v", "Part2_RTL/rtl.zip"], cwd=ROOT, capture_output=True, text=True)
result = {"archive": "Part2_RTL/rtl.zip", "archive_sha256": hashlib.sha256(ARCHIVE.read_bytes()).hexdigest(),
          "tracked": tracked.returncode == 0, "ignore_rule": ignored.stdout.strip(),
          "extraction_containment_checked": True, "extracted_verilog_count": len(extracted),
          "command": command, "native_exit": process.returncode,
          "result": "COMPILE_FAILED" if process.returncode else "COMPILE_PASSED",
          "errors": output.splitlines(), "log": "archive_probe.log", "source_design_files_modified": False}
(HERE / "archive_probe.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
print(json.dumps(result, indent=2))
