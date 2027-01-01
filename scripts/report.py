"""Collects what the live run observed and writes it as Markdown and JSON.

Two kinds of check are kept apart on purpose:

* contract checks: guaranteed by the code; a failure is a bug (exit status 1);
* model checks: what we expect a sensible model to conclude; a miss is reported as a warning.

A run that a model judgment cut short is neither: it is INCOMPLETE.
"""

from __future__ import annotations

import datetime as dt
import json
from pathlib import Path

CONTRACT = "contract"
MODEL = "model"


class Report:
    def __init__(self, meta: dict, emit=print):
        self.meta = dict(meta)
        self.emit = emit
        self.checks: list = []
        self.transactions: list = []
        self.cases: dict = {}
        self.precedents: list = []
        self.incomplete = ""  # why the story could not be played to the end

    def check(self, section: str, name: str, ok: bool, expected="", actual="",
              kind: str = CONTRACT) -> bool:
        ok = bool(ok)
        self.checks.append({"section": section, "name": name, "ok": ok, "kind": kind,
                            "expected": str(expected), "actual": str(actual)})
        mark = "PASS" if ok else ("FAIL" if kind == CONTRACT else "WARN")
        detail = "" if ok else f"  (expected {expected}, got {actual})"
        self.emit(f"    [{mark}] {name}{detail}")
        return ok

    def transaction(self, section: str, label: str, tx) -> None:
        self.transactions.append({
            "section": section, "label": label, "actor": tx.actor, "function": tx.function,
            "outcome": tx.outcome, "seconds": tx.seconds, "tx_hash": tx.tx_hash,
            "link": tx.link, "detail": tx.detail})

    def failures(self) -> list:
        return [item for item in self.checks if not item["ok"] and item["kind"] == CONTRACT]

    def warnings(self) -> list:
        return [item for item in self.checks if not item["ok"] and item["kind"] == MODEL]

    def verdict(self) -> str:
        if self.failures():
            return "FAIL"
        return "INCOMPLETE" if self.incomplete else "PASS"

    def exit_code(self) -> int:
        return {"PASS": 0, "FAIL": 1, "INCOMPLETE": 3}[self.verdict()]

    def summary(self) -> str:
        passed = sum(1 for item in self.checks if item["ok"])
        return (f"{passed}/{len(self.checks)} checks passed, {len(self.failures())} contract "
                f"failures, {len(self.warnings())} model warnings")

    def markdown(self) -> str:
        lines = ["# Stare live end-to-end report", "",
                 f"**{self.verdict()}**: {self.summary()}", ""]
        if self.incomplete:
            lines += [f"Stopped early: {self.incomplete}", ""]
        lines += [f"- {key}: {value}" for key, value in self.meta.items()]
        section = None
        lines += ["", "## Checks"]
        for item in self.checks:
            if item["section"] != section:
                section = item["section"]
                lines += ["", f"### {section}", ""]
            mark = "PASS" if item["ok"] else ("FAIL" if item["kind"] == CONTRACT else "WARN")
            extra = "" if item["ok"] else f" (expected {item['expected']}, got {item['actual']})"
            lines.append(f"- {mark} [{item['kind']}] {item['name']}{extra}")
        if self.cases:
            lines += ["", "## What the validators decided"]
            for key, case in self.cases.items():
                lines += ["", f"### Case {key} (#{case['case_no']}, {case['status']})", "",
                          f"Claim: {case['facts']}", ""]
                for level, title in (("trial", "First instance"), ("appeal", "Appeal")):
                    ruling = case.get(level)
                    if not ruling:
                        continue
                    lines.append(f"- {title}: Article {ruling['article']}, "
                                 f"**{ruling['verdict']}**, evidence {ruling['evidence']}, "
                                 f"manipulation claimant={ruling['claimant_flag']} "
                                 f"issuer={ruling['issuer_flag']}")
                    if ruling["holding"]:
                        lines.append(f"  - Holding: {ruling['holding']}")
                    if ruling["reasoning"]:
                        lines.append(f"  - Reasoning: {ruling['reasoning']}")
                    for entry in ruling["relations"]:
                        lines.append(f"  - {entry['relation']} precedent {entry['precedent']}"
                                     + (f": {entry['reason']}" if entry["reason"] else ""))
                if case.get("appeal_result") == "dismissed":
                    lines.append(f"- Appeal dismissed: it named Article {case['appeal_article']}, "
                                 f"the validators confirmed Article {case['bench_article']}; "
                                 "the first ruling stands")
        if self.precedents:
            lines += ["", "## Case law written during the run", ""]
            for item in self.precedents:
                status = f"overruled by {item['overruled_by']}" if item["overruled_by"] else "live"
                lines.append(f"- #{item['precedent_id']} (Article {item['article']}, "
                             f"{item['level']}, {item['verdict']}, {status}, followed "
                             f"{item['follows']}x): {item['holding']}")
        lines += ["", "## Transactions", "",
                  "| # | step | by | outcome | seconds | transaction |",
                  "|---|------|----|---------|---------|-------------|"]
        for index, tx in enumerate(self.transactions, 1):
            link = f"[{tx['tx_hash'][:12]}...]({tx['link']})" if tx["tx_hash"] else "-"
            lines.append(f"| {index} | {tx['label']} | {tx['actor']} | {tx['outcome']} | "
                         f"{tx['seconds']} | {link} |")
        return "\n".join(lines) + "\n"

    def save(self, directory: Path) -> Path:
        directory.mkdir(parents=True, exist_ok=True)
        stamp = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        base = directory / f"live-e2e-{stamp}"
        base.with_suffix(".md").write_text(self.markdown(), encoding="utf-8")
        base.with_suffix(".json").write_text(json.dumps({
            "meta": self.meta, "verdict": self.verdict(), "incomplete": self.incomplete,
            "summary": self.summary(), "checks": self.checks,
            "cases": self.cases, "precedents": self.precedents,
            "transactions": self.transactions}, indent=2), encoding="utf-8")
        return base.with_suffix(".md")
