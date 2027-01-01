"""Put each fixed defect back, one at a time, and require the tests to notice.

    python scripts/mutate.py              # every mutant (several minutes)
    python scripts/mutate.py 0 1 2        # only these

Each mutant is applied to a temporary copy of the project; the working tree is never touched.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUNNER = "v0.6.0-rc16"
CONTRACT = "contracts/stare.py"
CHAIN = "scripts/chain.py"
SCENARIO = "scripts/scenario.py"

# (what the defect would be, file, code now, code with the defect)
MUTANTS = [
    ("an appeal is heard without confirming the named article", CONTRACT,
     "if governing != number:", "if False:"),
    ("an exclusion defeats a claim without confirmation", CONTRACT,
     'if self._articles(code)[number - 1]["pct"] == 0:', "if False:"),
    ("the leader chooses follow or distinguish", CONTRACT,
     "            if not differs:\n                relation, reason = FOLLOW, \"\"\n"
     "            elif relation != OVERRULE:\n                relation = DISTINGUISH\n", ""),
    ("the defect of a refusal is not compared", CONTRACT,
     'return (mine["admissible"], mine["defect"]) == (theirs["admissible"], theirs["defect"])',
     'return mine["admissible"] == theirs["admissible"]'),
    ("two keys for one finding are accepted", CONTRACT,
     'if f"{side}_manipulation" in raw and f"{side}_flag" in raw:', "if False:"),
    ("an error page counts as evidence", CONTRACT,
     "if gl.nondet.web.get(url).status >= 400:", "if False:"),
    ("internal and wildcard-DNS hosts are accepted", CONTRACT,
     'if any(host == name or host.endswith("." + name) for name in _BLOCKED_HOSTS):',
     "if False:"),
    ("any port is accepted", CONTRACT,
     'or found.group(2) not in (None, ":443"):', ":"),
    ("a policy is admitted without its reserve", CONTRACT,
     "if int(code.reserve) < int(code.max_award) + int(code.bond):", "if False:"),
    ("a dismissed appeal publishes under a doubted article", CONTRACT,
     "publish = self._article_undoubted(case) and int(first.article) == governing",
     "publish = True"),
    ("a dismissed appeal uses up the other side's right", CONTRACT,
     "if not case.dismissed and self._may_appeal(case, code, other):", "if False:"),
    ("validators accept any confirmed article", CONTRACT,
     "        return leader_fn() == theirs\n\n    return gl.vm.run_nondet(leader_fn, validator_fn)"
     "\n\n\ndef _judge",
     "        return True\n\n    return gl.vm.run_nondet(leader_fn, validator_fn)"
     "\n\n\ndef _judge"),
    ("strings and booleans pass for numbers", CONTRACT,
     "if isinstance(value, bool) or not isinstance(value, int) or value < 0:", "if False:"),
    ("joiners can split a word", CONTRACT,
     'text = _STRAY_JOINER.sub("", _JOINER_RUN.sub("\\u200c", text))', "pass"),
    ("the confirmation is shown the case law", CONTRACT,
     "_case_blocks(brief, evidence_status, evidence, merits=False)",
     "_case_blocks(brief, evidence_status, evidence)"),
    ("a possibly pending transaction is sent again", SCENARIO,
     "if tx.sent and tx.outcome in (OK, UNKNOWN):", "if False:"),
    ("an unreadable receipt counts as refused", SCENARIO,
     'tx.outcome == REVERTED and state == "unchanged"',
     'tx.outcome != OK and state == "unchanged"'),
    ("a rate limit is retried after the transaction left", CHAIN,
     "or self._sent_since(actor, nonce):", "or False:"),
    ("status_name is ignored", CHAIN,
     '_field(receipt, "status_name"),', ""),
    ("deadlines use the local clock", CHAIN,
     "return int(time.time() + (self._skew or 0))", "return int(time.time())"),
]


def run_mutant(number: int) -> bool:
    """True when some test fails, which is what a mutant should cause."""
    name, path, old, new = MUTANTS[number]
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / "stare"
        shutil.copytree(ROOT, copy, ignore=shutil.ignore_patterns(
            "__pycache__", ".pytest_cache", ".live", "reports", ".git"))
        target = copy / path
        source = target.read_text()
        if source.count(old) != 1:
            raise SystemExit(f"mutant {number} no longer matches {path}: update scripts/mutate.py")
        target.write_text(source.replace(old, new))
        result = subprocess.run(
            [sys.executable, "-m", "pytest", "tests", "-x", "-q", "-p", "no:cacheprovider",
             "--ignore=tests/direct/test_fuzz.py"],
            cwd=copy, capture_output=True, text=True,
            env={**os.environ, "GENVM_VERSION": RUNNER})
    killed = result.returncode == 1  # 1 = tests ran and failed; anything else is a problem
    print(f"{'killed  ' if killed else 'SURVIVED'} {number:2d} {name}", flush=True)
    if not killed and result.returncode != 0:
        print(result.stdout[-2000:])
    return killed


def main() -> int:
    chosen = [int(value) for value in sys.argv[1:]] or range(len(MUTANTS))
    survived = [number for number in chosen if not run_mutant(number)]
    print(f"\n{len(chosen) - len(survived)}/{len(chosen)} mutants killed")
    return 1 if survived else 0


if __name__ == "__main__":
    raise SystemExit(main())
