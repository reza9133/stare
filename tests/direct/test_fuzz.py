"""Random operation sequences, with invariants that must hold after any of them.

Direct Mode does not roll storage back when a call reverts, which is useful here: every rejected
call must leave storage byte-for-byte untouched, proving that all checks happen before effects.
Any exception other than the contract's own UserError is treated as a bug.
"""

import json
import os
import random

import pytest

from tests.direct.support import (
    ADMISSION, APPEAL, ARTICLES, BOND, CONFIRM, DOCKET, MAX_AWARD, REVIEW, RULING_WINDOW, TRIAL,
    WINDOW, addr,
)

# A deeper hunt: STARE_FUZZ_STEPS=900 STARE_FUZZ_FIRST=100 STARE_FUZZ_SEEDS=16 pytest ...
STEPS = int(os.environ.get("STARE_FUZZ_STEPS", "600"))
FIRST = int(os.environ.get("STARE_FUZZ_FIRST", "0"))
SEEDS = int(os.environ.get("STARE_FUZZ_SEEDS", "6"))
CODE_IDS = ("p0", "p1", "p2", "p3")


def storage(vm):
    return {slot: data.rstrip(b"\0") for slot, data in vm._storage.snapshot().items()
            if data.rstrip(b"\0")}


class Fuzzer:
    def __init__(self, court, seed):
        self.court = court
        self.vm = court.vm
        self.contract = court.contract
        self.rng = random.Random(seed)
        self.issuers = [court.issuer, court.actors[11]]
        self.claimants = court.actors[1:11]
        self.done = {}
        self.rejected = 0
        self.vm.mock_llm(REVIEW, '{"acceptable": "yes"}')

    def pick(self, items):
        return self.rng.choice(items)

    def chance(self, p):
        return self.rng.random() < p

    def call(self, name, sender, function, *args):
        before = storage(self.vm)
        self.vm.sender = sender
        self.vm._captured_validators.clear()
        try:
            result = getattr(self.contract, function)(*args)
        except Exception as error:  # noqa: BLE001
            assert type(error).__name__ == "UserError", f"{function}{args}: {error!r}"
            assert storage(self.vm) == before, f"{function}{args} changed state and then failed"
            self.rejected += 1
            return None
        self.done[name] = self.done.get(name, 0) + 1
        # Whatever a leader produced, an honest validator with the same inputs accepts it.
        for index in range(len(self.vm._captured_validators)):
            assert self.vm.run_validator(index=index) is True, \
                f"{function}{args}: validator {index} disagreed"
        return result if result is not None else True

    # -- reading
    def cases(self, *states):
        total = self.contract.get_info()["case_total"]
        found = [self.contract.get_case(number) for number in range(1, total + 1)]
        return [case for case in found if not states or case["status"] in states]

    def who(self, case, side=None):
        issuer = next(a for a in self.court.actors if addr(a) == case["issuer"])
        claimant = next(a for a in self.court.actors if addr(a) == case["claimant"])
        if self.chance(0.08):
            return self.court.stranger
        if side == "issuer":
            return issuer
        if side == "claimant":
            return claimant
        return self.pick([issuer, claimant])

    def some_case(self, *states):
        found = self.cases(*states)
        if found and not self.chance(0.1):
            return self.pick(found)
        anything = self.cases()
        return self.pick(anything) if anything else None

    # -- random model answers
    def ruling(self, issuer, code_id, article):
        verdict = self.pick(["upheld", "rejected"])
        relations = []
        for item in self.contract.get_binding_precedents(issuer, code_id, article):
            differs = item["verdict"] != verdict
            relation = self.pick(["distinguish", "overrule" if differs else "follow"])
            if self.chance(0.04):
                relation = self.pick(["follow", "overrule", "nonsense"])
            relations.append({"precedent": item["id"], "relation": relation,
                              "reason": "These facts are materially different."})
        answer = {
            "verdict": verdict,
            "relations": relations,
            "claimant_manipulation": "yes" if self.chance(0.08) else "no",
            "issuer_manipulation": "yes" if self.chance(0.08) else "no",
            "holding": f"Rule number {self.rng.randrange(10**6)} of this article applies here.",
            "reasoning": "Because.",
        }
        if self.chance(0.05):
            answer.pop(self.pick(list(answer)))
        return json.dumps(answer)

    def warm_up(self):
        """Funded claimants and two admitted policies per issuer, so that cases dominate."""
        for who in self.claimants:
            self.court.deposit(who, 10**17)
        for issuer in self.issuers:
            self.court.deposit(issuer, 10**18)
            for code_id in ("p0", "p1"):
                self.court.open_policy(issuer=issuer, code_id=code_id, reserve=10**17,
                                       fund=False)

    def confirmation(self, case, named):
        """Usually agrees with the named article, sometimes finds another one."""
        articles = self.contract.get_code(case["issuer"], case["code_id"])["articles"]
        found = named if self.chance(0.65) else self.rng.randrange(0, len(articles) + 1)
        self.vm.mock_llm(CONFIRM, json.dumps({"article": found}))
        excluded = 1 <= named <= len(articles) and articles[named - 1]["pct"] == 0
        return found, excluded

    # -- actions
    def deposit(self):
        who = self.pick(self.issuers + self.claimants + [self.court.stranger])
        self.court.deposit(who, self.rng.randrange(1, 30) * 10**15)

    def publish(self):
        issuer = self.pick(self.issuers)
        articles = json.dumps(ARTICLES[: self.rng.randrange(1, 4)])
        self.call("publish", issuer, "publish_code", self.pick(CODE_IDS), "Fund", articles,
                  MAX_AWARD, BOND, self.rng.randrange(3, 40) * 10**15, WINDOW, WINDOW, WINDOW)

    def certify(self):
        verdict = "no" if self.chance(0.1) else "yes"
        self.vm.mock_llm(ADMISSION, json.dumps({"admissible": verdict, "defect": "none"}))
        self.call("certify", self.pick(self.issuers), "certify_code", self.pick(CODE_IDS))

    def reserve(self):
        issuer, code_id = self.pick(self.issuers), self.pick(CODE_IDS)
        kind = self.pick(["top_up", "top_up", "withdraw", "withdraw", "retire"])
        if kind == "retire" and not self.chance(0.04):
            return
        if kind == "retire":
            self.call("retire", issuer, "retire_code", code_id)
        else:
            function = "top_up_reserve" if kind == "top_up" else "withdraw_reserve"
            self.call(kind, issuer, function, code_id, self.rng.randrange(0, 20) * 10**15)

    def file(self):
        issuer, code_id = addr(self.pick(self.issuers)), self.pick(CODE_IDS)
        if not self.chance(0.1):  # mostly aim at a policy that exists
            entry = self.pick(self.contract.list_codes(0, 20))
            issuer, code_id = entry["issuer"], entry["code_id"]
        claimant = self.pick(self.claimants + self.issuers[:1])
        url = self.pick(["", "https://example.org/a"])
        self.call("file", claimant, "file_case", issuer, code_id,
                  "A claim with facts that are long enough.", url,
                  self.pick([10**14, 10**15, MAX_AWARD, MAX_AWARD * 3, 1]))

    def withdraw_case(self):
        case = self.some_case("filed")
        if case and self.chance(0.3):
            self.call("withdraw_case", self.who(case, "claimant"), "withdraw_case",
                      case["case_no"])

    def docket(self):
        case = self.some_case("filed")
        if not case:
            return
        article = self.pick([0, 1, 1, 1, 2, 2, 2, 2, 2, 3, 3, 7])
        self.vm.mock_llm(DOCKET, json.dumps({"article": article}))
        self.call("docket", self.who(case), "docket_case", case["case_no"])

    def answer(self):
        case = self.some_case("docketed")
        if case:
            self.call("answer", self.who(case, "issuer"), "answer_case", case["case_no"],
                      "The issuer's answer to this claim.")

    def adjudicate(self):
        case = self.some_case("docketed")
        if not case:
            return
        article = max(case["article"], 1)
        found, excluded = self.confirmation(case, article)
        if excluded:  # the hearing runs under whatever the confirmation found
            article = max(found, 1)
        self.vm.mock_llm(TRIAL, self.ruling(case["issuer"], case["code_id"], article))
        self.call("adjudicate", self.who(case), "adjudicate", case["case_no"])

    def appeal(self):
        case = self.some_case("ruled")
        if case:
            side = self.pick(["claimant", "issuer"])
            sender = self.who(case, side)
            if self.court.credit(sender) < 2 * BOND:
                self.court.deposit(sender, 2 * BOND)
            article = self.pick([0, 1, 1, 1, 2, 2, 3, 5])
            self.call("appeal", sender, "appeal", case["case_no"], article,
                      "An argument for a different result.")

    def reply(self):
        case = self.some_case("appealed")
        if case:
            other = "issuer" if case["appellant"] == "claimant" else "claimant"
            self.call("reply", self.who(case, other), "reply_appeal", case["case_no"],
                      "A reply to the appeal that was filed.")

    def hear(self):
        case = self.some_case("appealed")
        if not case:
            return
        article = max(case["appeal_article"], 1)
        self.confirmation(case, article)
        self.vm.mock_llm(APPEAL, self.ruling(case["issuer"], case["code_id"], article))
        self.call("hear", self.who(case), "hear_appeal", case["case_no"])

    def finalize(self):
        case = self.some_case("ruled")
        if case and self.chance(0.6):  # leave some rulings open long enough to be appealed
            self.call("finalize", self.court.stranger, "finalize", case["case_no"])

    def expire(self):
        case = self.some_case("filed", "docketed", "appealed")
        if case:
            self.call("expire", self.court.stranger, "expire", case["case_no"])

    def wait(self):
        self.court.forward(self.pick([60, WINDOW // 2, WINDOW, WINDOW, WINDOW + 1]))
        if self.chance(0.012):
            self.court.forward(RULING_WINDOW)

    def cash_out(self):
        who = self.pick(self.issuers + self.claimants)
        if self.chance(0.5):
            owed = self.court.credit(who)
            if self.call("withdraw_credit", who, "withdraw_credit") is not None:
                self.vm._balances[self.court._key()] = self.court.balance() - owed

    def run(self, steps):
        actions = [
            (self.deposit, 3), (self.publish, 2), (self.certify, 2), (self.reserve, 3),
            (self.file, 14), (self.withdraw_case, 2), (self.docket, 14), (self.answer, 7),
            (self.adjudicate, 16), (self.appeal, 24), (self.reply, 10), (self.hear, 20),
            (self.finalize, 8), (self.expire, 9), (self.wait, 7), (self.cash_out, 2),
        ]
        functions, weights = zip(*actions)
        for step in range(steps):
            self.rng.choices(functions, weights)[0]()
            if step % 20 == 19:
                self.check()
        self.check()

    # -- invariants
    def check(self):
        self.court.check_books()
        info = self.contract.get_info()
        law = {n: self.contract.get_precedent(n) for n in range(1, info["precedent_total"] + 1)}
        cases = {case["case_no"]: case for case in self.cases()}
        follows = dict.fromkeys(law, 0)
        for number, item in law.items():
            case = cases[item["case_no"]]
            assert case["status"] == "final" and case["precedent_id"] == number
            final = case["appeal"] or case["trial"]
            assert (item["verdict"], item["holding"], item["article"]) == \
                (final["verdict"], final["holding"], final["article"])
            assert item["level"] == ("appellate" if case["appeal"] else "trial")
            assert not final["claimant_flag"]
            assert not (case["appeal_result"] == "dismissed"
                        and case["bench_article"] != case["trial"]["article"])
            for entry in final["relations"]:
                if entry["relation"] == "follow":
                    follows[entry["precedent"]] += 1
            if item["overruled_by"]:
                later = law[item["overruled_by"]]
                assert later["precedent_id"] > number and later["level"] == "appellate"
                assert later["verdict"] != item["verdict"]
                assert later["article"] == item["article"]
        assert {n: item["follows"] for n, item in law.items()} == follows
        for case in cases.values():
            trial, bench = case["trial"], case["appeal"]
            # A ruling under the appellant's article exists only if the validators confirmed it.
            if bench:
                assert bench["article"] == case["appeal_article"] == case["bench_article"]
            if case["appeal_result"] == "dismissed":
                assert bench is None and case["status"] in ("final", "ruled")
                assert case["bench_article"] != case["appeal_article"]
                if case["status"] == "final":
                    assert case["award_wei"] == trial["award_wei"]
                else:  # held open for the other side only
                    assert case["dismissed"] == case["appellant"]
            if case["dismissed"] and case["status"] == "appealed":
                assert case["appellant"] != case["dismissed"]
            # An exclusion decides a first ruling only after the evidence confirmed it.
            if trial and trial["article"] and not case["appellant"]:
                articles = self.contract.get_code(case["issuer"], case["code_id"])["articles"]
                if articles[trial["article"] - 1]["pct"] == 0:
                    assert case["bench_article"] == trial["article"]
                    assert trial["award_wei"] == 0
            assert case["award_wei"] <= case["requested_wei"]
            for ruling in (case["trial"], case["appeal"]):
                if not ruling:
                    continue
                for entry in ruling["relations"]:
                    earlier = law[entry["precedent"]]
                    same = earlier["verdict"] == ruling["verdict"]
                    if not ruling["claimant_flag"]:  # the label follows from the verdicts
                        assert (entry["relation"] == "follow") == same
                        assert (entry["reason"] == "") == same
            if case["status"] in ("filed", "docketed", "ruled", "appealed"):
                assert case["precedent_id"] == 0 and case["award_wei"] == 0


@pytest.mark.parametrize("seed", range(FIRST, FIRST + SEEDS))
def test_random_sequences_keep_every_invariant(court, seed):
    fuzzer = Fuzzer(court, seed)
    fuzzer.warm_up()
    fuzzer.run(STEPS)
    assert fuzzer.done.get("file", 0) > 10, fuzzer.done
    assert fuzzer.done.get("finalize", 0) + fuzzer.done.get("hear", 0) > 4, fuzzer.done
    assert fuzzer.rejected > 10
