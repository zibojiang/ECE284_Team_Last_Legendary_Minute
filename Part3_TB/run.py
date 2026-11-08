"""Launch the repository's verification module from any working directory.

The default launches current instruction-interface core_tb verification. --numeric selects
the signed/unsigned boundary test. Tool paths are explicit external dependencies.
"""
from pathlib import Path
import subprocess
import sys


def main():
    args = sys.argv[1:]
    module = "Part4_Verification.scripts.run_template_tb"
    if args and args[0] == "--numeric":
        module = "Part4_Verification.scripts.verify_course_numeric"
        args = args[1:]
    return subprocess.call([sys.executable, "-B", "-m", module, *args],
                           cwd=Path(__file__).resolve().parents[1])


if __name__ == "__main__":
    raise SystemExit(main())
