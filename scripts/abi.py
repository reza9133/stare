"""Generate the ABI with the SDK of the pinned GenVM runner.

Studio builds this schema when a contract is deployed, so a contract that fails here would fail
there. ``genvm-lint schema`` (0.11.0) cannot unpack GenVM v0.4 ``.zip`` runners, hence this tool.

    python scripts/abi.py                 # write artifacts/stare.abi.json
    python scripts/abi.py --check         # fail if the tracked ABI is stale
"""

from __future__ import annotations

import importlib.util
import json
import os
import sys
from pathlib import Path
from unittest.mock import MagicMock

ROOT = Path(__file__).resolve().parents[1]
CONTRACT = ROOT / "contracts" / "stare.py"
ABI = ROOT / "artifacts" / "stare.abi.json"
RUNNER = "v0.6.0-rc16"


def generate(runner: str = RUNNER) -> dict:
    import numpy  # noqa: F401  (the SDK registers numpy types only if numpy is loaded)

    wasi = MagicMock()
    wasi.FAKE_VM = True
    sys.modules["_genlayer_wasi"] = wasi
    os.environ["GENERATING_DOCS"] = "true"

    from gltest.direct.sdk_loader import setup_sdk_paths

    setup_sdk_paths(CONTRACT, runner)
    from genlayer._internal.get_schema import get_schema

    spec = importlib.util.spec_from_file_location("stare_contract", CONTRACT)
    module = importlib.util.module_from_spec(spec)
    sys.modules["stare_contract"] = module
    spec.loader.exec_module(module)
    return get_schema(module.Stare)


def main() -> int:
    schema = generate()
    text = json.dumps(schema, indent=2) + "\n"
    methods = schema["methods"]
    views = sum(1 for method in methods.values() if method.get("readonly"))
    print(f"runner={RUNNER} methods={len(methods)} view={views} write={len(methods) - views}")
    if "--check" in sys.argv:
        if not ABI.exists() or ABI.read_text() != text:
            print("artifacts/stare.abi.json is stale: run python scripts/abi.py")
            return 1
        print("ABI is up to date")
        return 0
    ABI.parent.mkdir(exist_ok=True)
    ABI.write_text(text)
    print(f"wrote {ABI.relative_to(ROOT)}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
