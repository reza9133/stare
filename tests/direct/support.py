"""Shared helpers for the Stare Direct Mode tests."""

import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2]))

CONTRACT = "contracts/stare.py"
RUNNER = "v0.6.0-rc16"
NOW = "2026-10-01T12:00:00Z"
NOW_TS = int(datetime(2026, 10, 1, 12, 0, tzinfo=timezone.utc).timestamp())
HOUR = 3600
DAY = 24 * HOUR
RULING_WINDOW = 3 * DAY

MAX_AWARD = 4 * 10**15
BOND = 2 * 10**14
RESERVE = 5 * 10**16
WINDOW = HOUR
CODE_ID = "oss-fund"
TITLE = "Open source support fund"
ARTICLES = [
    {"pct": 100, "text": "A project qualifies for the full grant if the license file it links "
                         "shows a permissive license: MIT, BSD or Apache 2.0."},
    {"pct": 50, "text": "A project under a weak copyleft license such as LGPL or MPL 2.0 "
                        "qualifies for half of the requested grant."},
    {"pct": 0, "text": "Projects under the GPL or AGPL, and closed-source projects, are not "
                       "eligible for any grant."},
]
FACTS = "Our web framework is maintained in the open and its license file is linked below."
URL = "https://example.org/project/LICENSE"
PAGE = "Permission is hereby granted, free of charge (MIT License)."
HOLDING = "A project whose linked license file shows a permissive license qualifies."

ADMISSION = r"\[STARE:ADMISSION\]"
DOCKET = r"\[STARE:DOCKET\]"
TRIAL = r"\[STARE:TRIAL\]"
APPEAL = r"\[STARE:APPEAL\]"
CONFIRM = r"\[STARE:CONFIRM\]"
REVIEW = r"\[STARE:REVIEW\]"


def at(timestamp):
    return datetime.fromtimestamp(timestamp, timezone.utc).isoformat().replace("+00:00", "Z")


def addr(value):
    return "0x" + value.hex().lower().removeprefix("0x")


def certificate(admissible="yes", defect="none", note="The policy can be applied."):
    return json.dumps({"admissible": admissible, "defect": defect, "note": note})


def ruling(verdict="upheld", relations=(), claimant="no", issuer="no", holding=HOLDING,
           reasoning="The linked page shows a permissive license."):
    """``relations`` is a list of (precedent id, relation, reason)."""
    return json.dumps({
        "verdict": verdict,
        "relations": [{"precedent": number, "relation": relation, "reason": reason}
                      for number, relation, reason in relations],
        "claimant_manipulation": claimant,
        "issuer_manipulation": issuer,
        "holding": holding,
        "reasoning": reasoning,
    })


class Court:
    """A deployed contract plus the bookkeeping Direct Mode does not do (native balance)."""

    def __init__(self, vm, deploy, actors, *, start=NOW_TS):
        self.vm = vm
        self.actors = actors
        self.issuer = actors[0]
        self.alice = actors[1]
        self.bob = actors[2]
        self.carol = actors[3]
        self.stranger = actors[4]
        self.clock = start
        vm.warp(at(start))
        self.contract = deploy(CONTRACT, sdk_version=RUNNER)

    # -- time and money
    def warp(self, timestamp):
        self.clock = timestamp
        self.vm.warp(at(timestamp))

    def forward(self, seconds):
        self.warp(self.clock + seconds)

    def _key(self):
        address = self.vm._contract_address
        return bytes(address) if hasattr(address, "__bytes__") else address

    def balance(self):
        return self.vm._balances.get(self._key(), 0)

    def deposit(self, who, amount):
        self.vm.sender = who
        self.vm.value = amount
        assert self.contract.deposit_credit() == amount
        self.vm.value = 0
        self.vm._balances[self._key()] = self.balance() + amount

    def withdraw(self, who):
        owed = self.credit(who)
        self.vm.sender = who
        self.contract.withdraw_credit()
        self.vm._balances[self._key()] = self.balance() - owed
        return owed

    def credit(self, who):
        return self.contract.get_available_credit(addr(who))

    # -- policies
    def publish(self, *, code_id=CODE_ID, issuer=None, title=TITLE, articles=None,
                max_award=MAX_AWARD, bond=BOND, reserve=RESERVE, answer_window=WINDOW,
                appeal_window=WINDOW, notice=WINDOW, fund=True):
        issuer = issuer if issuer is not None else self.issuer
        if fund:
            self.deposit(issuer, reserve)
        self.vm.sender = issuer
        text = articles if isinstance(articles, str) else json.dumps(
            ARTICLES if articles is None else articles)
        return self.contract.publish_code(
            code_id, title, text, max_award, bond, reserve, answer_window, appeal_window, notice)

    def certify(self, answer=None, *, code_id=CODE_ID, issuer=None):
        self.vm.mock_llm(ADMISSION, answer or certificate())
        self.vm.sender = issuer if issuer is not None else self.issuer
        self.contract.certify_code(code_id)

    def open_policy(self, **kwargs):
        self.publish(**kwargs)
        self.certify(code_id=kwargs.get("code_id", CODE_ID), issuer=kwargs.get("issuer"))

    def code(self, code_id=CODE_ID, issuer=None):
        return self.contract.get_code(addr(issuer or self.issuer), code_id)

    # -- cases
    def file(self, claimant=None, *, facts=FACTS, url=URL, amount=MAX_AWARD, code_id=CODE_ID,
             issuer=None, bond=BOND, fund=True):
        claimant = claimant if claimant is not None else self.alice
        if fund:
            self.deposit(claimant, bond)
        self.vm.sender = claimant
        return self.contract.file_case(
            addr(issuer or self.issuer), code_id, facts, url, amount)

    def docket(self, number, article=1, *, caller=None):
        self.vm.mock_llm(DOCKET, json.dumps({"article": article}))
        self.vm.sender = caller if caller is not None else self.alice
        self.contract.docket_case(number)

    def answer(self, number, text="The linked license file settles this matter.", who=None):
        self.vm.sender = who if who is not None else self.issuer
        self.contract.answer_case(number, text)

    def evidence(self, body=PAGE):
        self.vm.mock_web(r".*", {"status": 200, "body": body})

    def bench_finds(self, article):
        """What the confirmation call will answer: the article that governs."""
        self.vm.mock_llm(CONFIRM, json.dumps({"article": article}))

    def adjudicate(self, number, answer=None, *, caller=None, review="yes", confirm=None):
        self.evidence_default()
        self.bench_finds(self.case(number)["article"] if confirm is None else confirm)
        self.vm.mock_llm(TRIAL, answer or ruling())
        self.vm.mock_llm(REVIEW, json.dumps({"acceptable": review}))
        self.vm.sender = caller if caller is not None else self.issuer
        self.contract.adjudicate(number)

    def evidence_default(self):
        if not self.vm._web_mocks:
            self.evidence()

    def appeal(self, number, article=1, argument="The first ruling read the article wrongly.",
               *, who=None, fund=True):
        who = who if who is not None else self.alice
        if fund:
            self.deposit(who, 2 * BOND)
        self.vm.sender = who
        self.contract.appeal(number, article, argument)

    def reply(self, number, text="The first ruling was correct and should stand.", who=None):
        self.vm.sender = who if who is not None else self.issuer
        self.contract.reply_appeal(number, text)

    def hear(self, number, answer=None, *, caller=None, review="yes", confirm=None):
        """By default the validators agree that the article the appellant named governs."""
        self.evidence_default()
        self.bench_finds(self.case(number)["appeal_article"] if confirm is None else confirm)
        self.vm.mock_llm(APPEAL, answer or ruling())
        self.vm.mock_llm(REVIEW, json.dumps({"acceptable": review}))
        self.vm.sender = caller if caller is not None else self.issuer
        self.contract.hear_appeal(number)

    def finalize(self, number, *, caller=None):
        self.vm.sender = caller if caller is not None else self.stranger
        self.contract.finalize(number)

    def expire(self, number, *, caller=None):
        self.vm.sender = caller if caller is not None else self.stranger
        self.contract.expire(number)

    def case(self, number):
        return self.contract.get_case(number)

    def to_ruling(self, claimant=None, *, article=1, answer=None, **file_kwargs):
        """file -> docket -> answer -> adjudicate."""
        claimant = claimant if claimant is not None else self.alice
        number = self.file(claimant, **file_kwargs)
        self.docket(number, article, caller=claimant)
        self.answer(number)
        self.adjudicate(number, answer)
        return number

    def decide(self, claimant=None, *, article=1, answer=None, **file_kwargs):
        """A full unappealed case: ruled, window passed, finalized."""
        number = self.to_ruling(claimant, article=article, answer=answer, **file_kwargs)
        self.forward(WINDOW)
        self.finalize(number)
        return number

    # -- invariants
    def check_books(self):
        """Every wei is accounted for, exactly."""
        books = self.contract.get_accounting()
        assert sum(self.credit(who) for who in self.actors) == books["total_credits"]
        reserves = case_bonds = appeal_bonds = 0
        for entry in self.contract.list_codes(0, 20):
            issuer, code_id = entry["issuer"], entry["code_id"]
            code = self.contract.get_code(issuer, code_id)
            reserves += code["reserve_wei"]
            committed = 0
            top = max(article["pct"] for article in code["articles"])
            for offset in range(0, code["case_count"], 20):
                for row in self.contract.list_cases(issuer, code_id, offset, 20):
                    case = self.case(row["case_no"])
                    if case["status"] in ("final", "expired", "withdrawn"):
                        continue
                    committed += case["requested_wei"] * top // 100 + case["filing_bond_wei"]
                    case_bonds += case["filing_bond_wei"]
                    if case["status"] == "appealed":
                        appeal_bonds += case["appeal_bond_wei"]
            assert code["reserved_wei"] == committed, "reserved must equal open claims"
            assert 0 <= code["reserved_wei"] <= code["reserve_wei"]
        assert reserves == books["total_reserves"]
        assert case_bonds == books["total_case_bonds"]
        assert appeal_bonds == books["total_appeal_bonds"]
        assert books["liabilities"] == books["contract_balance"] == self.balance()
        assert books["solvent"] is True
        return books
