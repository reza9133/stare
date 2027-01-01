"""Offline gate: source rules, linter, ABI and every test. Run it before deploying.

    python scripts/check.py            # everything
    python scripts/check.py --quick    # without the tests
"""

from __future__ import annotations

import ast
import hashlib
import os
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "stare.py"
RUNNER = "v0.6.0-rc16"
HEADER = [
    "# v0.4.0",
    '# { "Depends": "py-genlayer:kzybg95x1gn21dw72m7hyg0maaap04n4nx55j9yt6fkdqxtz6bz0" }',
]


def fail(message: str) -> None:
    raise SystemExit(f"check FAILED: {message}")


def run(*command: str) -> None:
    print("$", " ".join(command), flush=True)
    if subprocess.run(command, cwd=ROOT, env={**os.environ, "GENVM_VERSION": RUNNER}).returncode:
        fail(" ".join(command))


def main() -> int:
    raw = CONTRACT.read_bytes()
    if b"\r" in raw:
        fail("the contract must use LF line endings")
    if not raw.isascii():
        fail("the contract must be pure ASCII")
    source = raw.decode()
    if source.splitlines()[:2] != HEADER:
        fail("the first two lines must pin the GenVM version and the py-genlayer runner")
    ast.parse(source)

    linter = shutil.which("genvm-lint")
    if not linter:
        fail("genvm-lint is missing: pip install -r requirements.txt")
    run(linter, "lint", str(CONTRACT))
    run(sys.executable, "scripts/abi.py", "--check")
    if "--quick" not in sys.argv:
        run(sys.executable, "-m", "pytest", "tests", "-q")
    print(f"\ncontract sha256 {hashlib.sha256(raw).hexdigest()} ({len(raw)} bytes)")
    print("check PASSED")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
