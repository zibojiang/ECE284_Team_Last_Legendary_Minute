"""Shared XSim helpers extracted from the personal verifier; no legacy ISA imports."""
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import time

class VerificationFailure(Exception):
    def __init__(self, message, *, kind="comparison", exit_code=1, detail=None):
        super().__init__(message)
        self.kind, self.exit_code, self.detail = kind, exit_code, detail or {}


def write_json(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


class WindowsJob:
    """Own exactly one launched tool tree; no process enumeration or taskkill.

    The process starts suspended and joins this unnamed, non-inheritable job
    before any code runs. Descendants inherit membership and cannot break away.
    Closing our sole handle is a final kill-on-close safety net. The NT resume
    call is needed because Popen closes the primary thread handle internally;
    failure to resume is fatal and the suspended process is never left running.
    """

    def __init__(self):
        import ctypes
        from ctypes import wintypes
        self.ctypes = ctypes
        self.kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        self.ntdll = ctypes.WinDLL("ntdll")

        class BasicLimits(ctypes.Structure):
            _fields_ = [("process_time", ctypes.c_int64), ("job_time", ctypes.c_int64),
                        ("flags", wintypes.DWORD), ("min_working_set", ctypes.c_size_t),
                        ("max_working_set", ctypes.c_size_t), ("active_limit", wintypes.DWORD),
                        ("affinity", ctypes.c_size_t), ("priority", wintypes.DWORD),
                        ("scheduling", wintypes.DWORD)]

        class ExtendedLimits(ctypes.Structure):
            _fields_ = [("basic", BasicLimits), ("io", ctypes.c_uint64 * 6),
                        ("process_memory", ctypes.c_size_t), ("job_memory", ctypes.c_size_t),
                        ("peak_process_memory", ctypes.c_size_t), ("peak_job_memory", ctypes.c_size_t)]

        class Accounting(ctypes.Structure):
            _fields_ = [("user_time", ctypes.c_int64), ("kernel_time", ctypes.c_int64),
                        ("period_user_time", ctypes.c_int64), ("period_kernel_time", ctypes.c_int64),
                        ("page_faults", wintypes.DWORD), ("total", wintypes.DWORD),
                        ("active", wintypes.DWORD), ("terminated", wintypes.DWORD)]

        self.accounting_type = Accounting
        signatures = {
            "CreateJobObjectW": ([ctypes.c_void_p, wintypes.LPCWSTR], wintypes.HANDLE),
            "SetInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD], wintypes.BOOL),
            "AssignProcessToJobObject": ([wintypes.HANDLE, wintypes.HANDLE], wintypes.BOOL),
            "QueryInformationJobObject": ([wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD, ctypes.c_void_p], wintypes.BOOL),
            "TerminateJobObject": ([wintypes.HANDLE, wintypes.UINT], wintypes.BOOL),
            "CloseHandle": ([wintypes.HANDLE], wintypes.BOOL),
        }
        for name, (args, result) in signatures.items():
            function = getattr(self.kernel, name)
            function.argtypes, function.restype = args, result
        self.ntdll.NtResumeProcess.argtypes = [wintypes.HANDLE]
        self.ntdll.NtResumeProcess.restype = ctypes.c_long
        self.handle = self.kernel.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        limits = ExtendedLimits()
        limits.basic.flags = 0x00002000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
        if not self.kernel.SetInformationJobObject(self.handle, 9, ctypes.byref(limits), ctypes.sizeof(limits)):
            error = ctypes.WinError(ctypes.get_last_error())
            self.close()
            raise error

    def assign_and_resume(self, process):
        if not self.kernel.AssignProcessToJobObject(self.handle, int(process._handle)):
            raise self.ctypes.WinError(self.ctypes.get_last_error())
        status = self.ntdll.NtResumeProcess(int(process._handle))
        if status < 0:
            raise OSError(f"NtResumeProcess failed with NTSTATUS 0x{status & 0xffffffff:08x}")

    def accounting(self):
        value = self.accounting_type()
        if not self.kernel.QueryInformationJobObject(self.handle, 1, self.ctypes.byref(value),
                                                     self.ctypes.sizeof(value), None):
            raise self.ctypes.WinError(self.ctypes.get_last_error())
        return {"total_processes": value.total, "active_processes": value.active,
                "terminated_processes": value.terminated}

    def terminate_and_wait(self, exit_code, timeout=10):
        if not self.kernel.TerminateJobObject(self.handle, exit_code):
            raise self.ctypes.WinError(self.ctypes.get_last_error())
        deadline = time.monotonic() + timeout
        while True:
            state = self.accounting()
            if state["active_processes"] == 0:
                return state
            if time.monotonic() >= deadline:
                raise OSError(f"job termination incomplete after {timeout}s: {state}")
            time.sleep(0.05)

    def close(self):
        if self.handle:
            self.kernel.CloseHandle(self.handle)
            self.handle = None


def run_tool(command, cwd, log_name, timeout, commands):
    """Capture actual exit code and kill the launched process tree on timeout."""
    command = [str(item) for item in command]
    launch_command = command
    # Windows .bat tools necessarily invoke cmd.exe. Disallow cmd metacharacters
    # instead of treating arbitrary paths as trusted shell syntax.
    if os.name == "nt" and command[0].lower().endswith((".bat", ".cmd")):
        if any(any(ch in arg for ch in '&|<>^%!"\r\n') for arg in command):
            raise VerificationFailure("unsupported shell metacharacter in tool argument", kind="setup", exit_code=2)
        # Quote every token, including NAME=VALUE. Unquoted '=' is split by the
        # Vivado batch wrappers even though subprocess.list2cmdline would leave
        # it unquoted. Values above cannot escape these cmd.exe quotes.
        launch_command = 'cmd.exe /d /s /c "' + ' '.join('"' + arg + '"' for arg in command) + '"'
    path = cwd / log_name
    started = time.monotonic()
    record = {"argv": command, "cwd": str(cwd), "log": str(path), "timeout_seconds": timeout}
    commands.append(record)
    with path.open("w", encoding="utf-8") as stream:
        stream.write("COMMAND " + json.dumps(command) + "\n")
        stream.flush()
        job = None
        process = None
        try:
            if os.name == "nt":
                job = WindowsJob()
            process = subprocess.Popen(launch_command, cwd=cwd, stdout=stream, stderr=subprocess.STDOUT,
                                       stdin=subprocess.DEVNULL,
                                       creationflags=0x00000004 if job else 0)  # CREATE_SUSPENDED
            record["pid"] = process.pid
            if job:
                try:
                    job.assign_and_resume(process)
                except OSError:
                    # Assignment can fail under a restrictive parent job. This
                    # process has never run and therefore has no descendants.
                    process.kill()
                    process.wait(timeout=10)
                    raise
                record["process_tree"] = "Windows Job Object; assigned while suspended; kill-on-close"
            try:
                code = process.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                record["timed_out"] = True
                try:
                    if job:
                        record["job_before_termination"] = job.accounting()
                        record["job_after_termination"] = job.terminate_and_wait(124)
                    else:
                        process.kill()
                    process.wait(timeout=10)
                except (OSError, subprocess.TimeoutExpired) as cleanup_error:
                    record["cleanup_error"] = str(cleanup_error)
                    raise VerificationFailure(f"timeout cleanup failed: {cleanup_error}; log={path}",
                                              kind="cleanup", exit_code=3)
                record.update(returncode=process.returncode,
                              elapsed_seconds=round(time.monotonic() - started, 3))
                raise VerificationFailure(f"TIMEOUT after {timeout}s: {command[0]}; log={path}",
                                          kind="timeout", exit_code=124)
            if job:
                record["job_at_parent_exit"] = job.accounting()
        except OSError as error:
            record.update(returncode=process.returncode if process else None, error=str(error))
            raise VerificationFailure(f"cannot launch/manage {command[0]}: {error}", kind="tool", exit_code=3)
        finally:
            if job:
                job.close()
    record.update(returncode=code, elapsed_seconds=round(time.monotonic() - started, 3))
    output = path.read_text(encoding="utf-8", errors="replace")
    # Some simulator versions return zero after $fatal. The transcript and
    # required completion marker are checked in addition to the exit code.
    if code != 0 or re.search(r"(?im)^\s*(ERROR:|FATAL_ERROR:|Fatal:)", output):
        kind = "parameter" if re.search(r"PARAMETER_ERROR\s+\w+:", output) and "TB_INVALID_PARAMETER_NOT_REJECTED" not in output else "tool"
        raise VerificationFailure(f"tool failed (exit={code}): {command[0]}; log={path}\n{output[-2200:]}",
                                  kind=kind, exit_code=3)
    return output


def locate_tools(directory):
    if directory:
        base = Path(directory).resolve()
    elif os.environ.get("VIVADO_BIN"):
        base = Path(os.environ["VIVADO_BIN"]).resolve()
    elif shutil.which("xvlog"):
        base = Path(shutil.which("xvlog")).parent
    else:
        raise VerificationFailure("set --vivado-bin or VIVADO_BIN, or put XSim on PATH", kind="setup", exit_code=2)
    extension = ".bat" if os.name == "nt" else ""
    result = {name: base / (name + extension) for name in ("xvlog", "xelab", "xsim")}
    for path in result.values():
        if not path.is_file():
            raise VerificationFailure(f"missing tool: {path}; set --vivado-bin or VIVADO_BIN", kind="setup", exit_code=2)
    return result


def read_filelist(path, root):
    """Resolve repository-relative entries; never search a personal checkout."""
    root = Path(root).resolve()
    files = []
    for line in Path(path).read_text(encoding="ascii").splitlines():
        name = line.strip()
        if not name or name.startswith("#"):
            continue
        relative = Path(name)
        source = (root / relative).resolve()
        if relative.is_absolute() or not source.is_relative_to(root) or not source.is_file():
            raise VerificationFailure(f"invalid filelist source: {name}", kind="setup", exit_code=2)
        if source.suffix not in (".v", ".sv") or source in files:
            raise VerificationFailure(f"invalid/duplicate HDL source: {name}", kind="setup", exit_code=2)
        files.append(source)
    if not files:
        raise VerificationFailure("empty HDL filelist", kind="setup", exit_code=2)
    return files


def git_snapshot(root):
    """Git is optional in an exported source package; source hashes still apply."""
    root = Path(root).resolve()
    try:
        top = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=root,
                             capture_output=True, text=True, check=False)
        if top.returncode or Path(top.stdout.strip()).resolve() != root:
            return {"available": False, "reason": "standalone source package without its own Git metadata"}
        values = {"available": True}
        for key, args in {"head": ["rev-parse", "HEAD"], "branch": ["branch", "--show-current"],
                          "dirty_status": ["status", "--short"]}.items():
            values[key] = subprocess.check_output(["git", *args], cwd=root, text=True).strip()
        return values
    except OSError:
        return {"available": False, "reason": "Git executable unavailable; source hashes retained"}

