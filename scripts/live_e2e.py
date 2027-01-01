#!/usr/bin/env python3
"""End-to-end test of Stare on GenLayer Studionet, with real validators and a real model.

    python scripts/live_e2e.py --deploy              # deploy contracts/stare.py and run
    python scripts/live_e2e.py --address 0x...       # run against a contract you deployed
    python scripts/live_e2e.py --resume              # continue an interrupted run
    python scripts/live_e2e.py --address 0x... --check-only

Test accounts are generated on first use, stored in .live/accounts.json (git-ignored) and funded
with sim_fundAccount. A Markdown and a JSON report are written to reports/.
The run waits for an appeal window (--appeal-window) and a notice period (--notice), so it
cannot finish faster than those.

Exit status: 0 pass, 1 a contract check failed or the run broke off, 3 a model judgment left
nothing to continue with.
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import subprocess
import sys
import traceback
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from scripts.chain import EXPLORER_ADDRESS, ChainError, StudioChain, log  # noqa: E402
from scripts.report import Report  # noqa: E402
from scripts.scenario import FEE_BUFFER, Scenario  # noqa: E402

CONTRACT = ROOT / "contracts" / "stare.py"
LIVE_DIR = ROOT / ".live"
REPORT_DIR = ROOT / "reports"


def parse_args(argv):
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    target = parser.add_mutually_exclusive_group(required=True)
    target.add_argument("--deploy", action="store_true", help="deploy a fresh contract")
    target.add_argument("--address", help="use a deployed Stare contract")
    target.add_argument("--resume", action="store_true", help="continue the last run")
    parser.add_argument("--check-only", action="store_true", help="only read get_info and stop")
    parser.add_argument("--rpc", help="RPC URL (default: Studionet)")
    parser.add_argument("--wait-seconds", type=int, default=900, help="per transaction")
    parser.add_argument("--answer-window", type=int, default=900)
    parser.add_argument("--appeal-window", type=int, default=600)
    parser.add_argument("--notice", type=int, default=120)
    parser.add_argument("--leader-timeunits", type=int, default=300,
                        help="for model calls; 0 = SDK default")
    parser.add_argument("--validator-timeunits", type=int, default=600,
                        help="for model calls; 0 = SDK default")
    args = parser.parse_args(argv)
    if min(args.answer_window, args.appeal_window, args.notice) < 120:
        parser.error("windows and the notice period must be at least 120 seconds")
    return args


def load_json(path: Path) -> dict:
    return json.loads(path.read_text()) if path.exists() else {}


def save_json(path: Path, value: dict, *, mode: int | None = None) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(value, indent=2)
    if mode is not None:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
        try:
            os.write(fd, payload.encode("utf-8"))
        finally:
            os.close(fd)
        os.chmod(path, mode)
    else:
        path.write_text(payload, encoding="utf-8")


def load_keys(actors) -> dict:
    """Private keys of the test accounts, created once and reused."""
    from eth_account import Account

    path = LIVE_DIR / "accounts.json"
    keys = load_json(path)
    missing = [actor for actor in actors if actor not in keys]
    for actor in missing:
        keys[actor] = "0x" + bytes(Account.create().key).hex()
    if missing:
        save_json(path, keys, mode=0o600)
    elif path.exists():
        os.chmod(path, 0o600)
    return {actor: keys[actor] for actor in actors}


def git_commit() -> str:
    try:
        return subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=ROOT, text=True,
                                       stderr=subprocess.DEVNULL).strip()
    except Exception:  # noqa: BLE001
        return "unknown"


def package_version(name: str) -> str:
    try:
        return version(name)
    except PackageNotFoundError:
        return "not installed"


def main(argv=None, chain_factory=None) -> int:
    args = parse_args(argv)
    state_path = LIVE_DIR / "state.json"
    state = load_json(state_path)
    if args.resume:
        if not state.get("contract"):
            log("nothing to resume: .live/state.json has no contract")
            return 2
    else:
        state = {"run_id": dt.datetime.now(dt.timezone.utc).strftime("%Y%m%d%H%M%S"),
                 "contract": args.address or "", "answer_window": args.answer_window,
                 "appeal_window": args.appeal_window, "notice": args.notice}

    factory = chain_factory or StudioChain
    report = Report({"network": args.rpc or "studionet",
                     "started": dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds"),
                     "contract_sha256": hashlib.sha256(CONTRACT.read_bytes()).hexdigest(),
                     "git_commit": git_commit(),
                     "genlayer_py": package_version("genlayer-py")}, emit=print)
    exit_code = 0
    resumable = args.resume  # true once there is saved state to continue from
    try:
        chain = factory(load_keys(Scenario.ACTORS), contract=state["contract"],
                        rpc_url=args.rpc, wait_seconds=args.wait_seconds,
                        leader_units=args.leader_timeunits,
                        validator_units=args.validator_timeunits)
        if not state["contract"]:
            if chain.balance("issuer") < FEE_BUFFER:
                chain.fund("issuer", FEE_BUFFER)
            log("deploying contracts/stare.py")
            state["contract"] = chain.deploy("issuer", CONTRACT.read_text(encoding="utf-8"))
        log(f"contract: {state['contract']}  {EXPLORER_ADDRESS}{state['contract']}")
        report.meta["contract"] = state["contract"]
        report.meta["run_id"] = state["run_id"]
        scenario = Scenario(chain, report, run_id=state["run_id"],
                            answer_window=state["answer_window"],
                            appeal_window=state["appeal_window"], notice=state["notice"])
        if args.check_only:
            scenario.preflight()
            return report.exit_code()
        save_json(state_path, state)
        resumable = True
        scenario.run()
    except KeyboardInterrupt:
        log("interrupted" + (": run again with --resume" if resumable else ""))
        report.check("run", "the run finished", False, "finished", "interrupted")
        exit_code = 130
    except Exception as error:  # noqa: BLE001 - the report must be written whatever happens
        # Network trouble (OSError covers urllib and requests) needs no traceback.
        if not isinstance(error, (ChainError, OSError)) and type(error).__name__ != "GenLayerError":
            traceback.print_exc()  # unexpected: show where it came from
        hint = "  (run again with --resume)" if resumable else ""
        log(f"run stopped: {str(error)[:300]}{hint}")
        report.check("run", "the run finished", False, "finished",
                     f"{type(error).__name__}: {str(error)[:300]}")
        exit_code = 1
    if not args.check_only:
        path = report.save(REPORT_DIR)
        log(f"report: {path}")
    log(f"{report.verdict()}: {report.summary()}")
    return exit_code or report.exit_code()


if __name__ == "__main__":
    raise SystemExit(main())
