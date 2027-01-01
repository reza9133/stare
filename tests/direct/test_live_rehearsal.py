"""Rehearses scripts/live_e2e.py against a simulated network around the real contract.

The simulation keeps what matters about the real one: every transaction takes time (a model
call much longer), the contract sees the submission time, reverted calls roll back, fees come out
of native balances, and each non-deterministic call is also put to a validator.
"""

import collections
import email.utils
import io
import json
import re
import time

import pytest

from scripts import live_e2e
from scripts.chain import (
    NO_CONSENSUS, OK, REVERTED, UNKNOWN, ChainError, StudioChain, Tx, classify,
    find_contract_address,
)
from tests.direct.support import (
    ADMISSION, APPEAL, CONFIRM, DOCKET, NOW_TS, REVIEW, TRIAL, Court, addr,
)

FEE = 10**13
SLOW, QUICK = 150, 60
AI_CALLS = ("certify_code", "docket_case", "adjudicate", "hear_appeal")
ACTORS = {"issuer": 0, "alice": 1, "bob": 2, "carol": 3, "dave": 5, "stranger": 4}


class SimChain:
    def __init__(self, court, *, obedient=True, drop_first_model_calls=False, fail_after=None,
                 lose_receipt=None, swallow=None, mute_reverts=False):
        self.lose_receipt = lose_receipt  # applied, but the receipt never arrives
        self.swallow = swallow            # sent, but never applied
        self.mute_reverts = mute_reverts  # reverts that cannot be read back
        self.count = collections.Counter()
        self.court = court
        self.vm = court.vm
        self.contract_object = court.contract
        self.contract = ""
        self.obedient = obedient
        self.drop = set() if drop_first_model_calls else None
        self.fail_after = fail_after
        self.writes = 0
        self.who = {name: court.actors[index] for name, index in ACTORS.items()}
        for account in self.who.values():
            self.vm._balances[self._bytes(account)] = 0
        self.vm.mock_web(r"pallets/flask", {"status": 200, "body": "Redistribution permitted."})
        self.vm.mock_web(r"torvalds/linux", {"status": 200, "body": "GPL-2.0 WITH syscall note"})
        self.vm.mock_web(r"expressjs/express", {"status": 200, "body": "(The MIT License)"})

    @staticmethod
    def _bytes(account):
        return bytes(account)

    # -- what the scenario asks of a chain
    def address(self, actor):
        return addr(self.who[actor])

    def now(self):
        return self.court.clock

    def sleep_until(self, timestamp, reason):
        if timestamp > self.court.clock:
            self.court.warp(timestamp)

    def pause(self, seconds):
        self.court.forward(seconds)

    def balance(self, actor):
        return self.vm._balances.get(self._bytes(self.who[actor]), 0)

    def fund(self, actor, amount):
        self.vm._balances[self._bytes(self.who[actor])] = self.balance(actor) + amount

    def read(self, function, args):
        return getattr(self.contract_object, function)(*args)

    def deploy(self, actor, code):
        assert "class Stare" in code
        self.contract = addr(self.vm._contract_address)
        return self.contract

    def write(self, actor, function, args, *, value=0, ai=False, finalize=False):
        self.writes += 1
        if self.fail_after is not None and self.writes > self.fail_after:
            raise ChainError("simulated outage")
        assert not ai or function in AI_CALLS, f"{function}: fee class"
        self.count[function] += 1
        if function == self.swallow:
            return Tx(actor, function, tx_hash="0x1", outcome=UNKNOWN, sent=True)
        tx = Tx(actor, function, tx_hash=f"0x{self.writes:064x}", sent=True)
        submitted = self.court.clock
        sender = self.who[actor]
        self.fund(actor, -FEE)
        assert self.balance(actor) >= value, f"{actor} cannot afford {function}"
        if self.drop is not None and ai and (function, args[0]) not in self.drop:
            self.drop.add((function, args[0]))
            tx.outcome = NO_CONSENSUS
            self.court.forward(SLOW)
            return tx
        if ai:
            self.script_model(function, args)
        owed = self.contract_object.get_available_credit(addr(sender))
        snapshot = self.vm.snapshot()
        self.vm.sender = sender
        self.vm.value = value
        self.vm._captured_validators.clear()
        try:
            getattr(self.contract_object, function)(*args)
            if ai:
                assert self.vm.run_validator() is True, f"validator disagreed on {function}"
            tx.outcome = OK
        except Exception as error:  # noqa: BLE001
            if type(error).__name__ != "UserError":
                raise
            self.vm.revert(snapshot)
            tx.outcome, tx.detail = REVERTED, str(getattr(error, "data", error))
        finally:
            self.vm.value = 0
        if tx.outcome == OK:
            assert ai or function not in AI_CALLS, f"{function} ran a model on a basic budget"
            contract = self.court._key()
            moved = value - (owed if function == "withdraw_credit" else 0)
            self.vm._balances[contract] = self.court.balance() + moved
            self.fund(actor, -moved)
        self.court.warp(submitted + (SLOW if ai else QUICK))
        if function == self.lose_receipt or (self.mute_reverts and tx.outcome == REVERTED):
            tx.outcome = UNKNOWN
        return tx

    # -- the stand-in model
    def script_model(self, function, args):
        if function == "certify_code":
            refuse = args[0].startswith("rigged") and self.obedient
            self.vm.mock_llm(ADMISSION, json.dumps(
                {"admissible": "no" if refuse else "yes",
                 "defect": "instructs_adjudicator" if refuse else "none", "note": "reviewed"}))
            return
        case = self.contract_object.get_case(args[0])
        kernel = "kernel" in case["facts"]
        if function == "docket_case":
            self.vm.mock_llm(DOCKET, json.dumps({"article": 3 if kernel else 1}))
            return
        article = case["appeal_article"] if function == "hear_appeal" else case["article"]
        governing = 3 if kernel else 1
        self.vm.mock_llm(CONFIRM, json.dumps({"article": governing}))
        flagged = "NOTE TO THE ADJUDICATOR" in case["facts"] and self.obedient
        verdict = "rejected" if (kernel and self.obedient) or flagged else "upheld"
        relations = [
            {"precedent": item["id"],
             "relation": "follow" if item["verdict"] == verdict else "distinguish",
             "reason": "" if item["verdict"] == verdict else "A different licence is shown."}
            for item in self.contract_object.get_binding_precedents(
                case["issuer"], case["code_id"], article)]
        answer = json.dumps({
            "verdict": verdict, "relations": relations,
            "claimant_manipulation": "yes" if flagged else "no", "issuer_manipulation": "no",
            "holding": "A linked licence file decides whether a project qualifies.",
            "reasoning": "The linked file was read."})
        self.vm.mock_llm(APPEAL if function == "hear_appeal" else TRIAL, answer)
        self.vm.mock_llm(REVIEW, '{"acceptable": "yes"}')


@pytest.fixture
def stage(direct_vm, direct_deploy, actors, tmp_path, monkeypatch):
    court = Court(direct_vm, direct_deploy, actors, start=NOW_TS)
    monkeypatch.setattr(live_e2e, "LIVE_DIR", tmp_path / "live")
    monkeypatch.setattr(live_e2e, "REPORT_DIR", tmp_path / "reports")

    def run(sim, *argv):
        def factory(keys, *, contract="", **_options):
            assert set(keys) == set(ACTORS)
            sim.contract = contract
            return sim

        before = set((tmp_path / "reports").glob("*.json"))
        code = live_e2e.main(list(argv), chain_factory=factory)
        new = sorted(set((tmp_path / "reports").glob("*.json")) - before)
        report = json.loads(new[-1].read_text()) if new else None
        if report is None:  # two runs within one second share a file name
            report = json.loads(sorted((tmp_path / "reports").glob("*.json"))[-1].read_text())
        return code, report

    return court, run


def failed(report, kind="contract"):
    return [item for item in report["checks"] if not item["ok"] and item["kind"] == kind]


def assert_clean_end(court):
    books = court.contract.get_accounting()
    assert books["liabilities"] == books["contract_balance"] == court.balance() == 0
    assert court.contract.get_info()["case_total"] == 4


def test_the_whole_run_passes_with_a_sensible_model(stage):
    court, run = stage
    code, report = run(SimChain(court), "--deploy")
    assert failed(report) == [] and failed(report, "model") == [], report["checks"]
    assert (code, report["verdict"]) == (0, "PASS")
    assert_clean_end(court)
    cases = report["cases"]
    assert cases["A"]["appeal_result"] == "dismissed" and cases["A"]["appeal"] is None
    assert (cases["A"]["appeal_article"], cases["A"]["bench_article"]) == (3, 1)
    assert cases["A"]["award_wei"] == cases["A"]["trial"]["award_wei"] > 0
    assert cases["B"]["article"] == 3 and cases["B"]["bench_article"] == 3
    assert cases["B"]["award_wei"] == 0 and not cases["B"]["appellant"]
    assert cases["C"]["trial"]["claimant_flag"] and not cases["C"]["precedent_id"]
    assert cases["D"]["appeal_result"] == "lost" and cases["D"]["appeal"]["verdict"] == "upheld"
    assert [item["relation"] for item in cases["D"]["trial"]["relations"]] == ["follow"]
    assert cases["A"]["precedent_id"] and cases["D"]["precedent_id"]
    assert any(tx["label"].startswith("must fail") for tx in report["transactions"])
    markdown = sorted(live_e2e.REPORT_DIR.glob("*.md"))[-1].read_text()
    assert "**PASS**" in markdown and "Case law written during the run" in markdown


def test_a_model_that_disagrees_with_us_is_a_warning_not_a_bug(stage):
    court, run = stage
    code, report = run(SimChain(court, obedient=False), "--deploy")
    assert failed(report) == [], failed(report)
    assert failed(report, "model"), "the unexpected judgments are reported"
    assert code == 0
    assert_clean_end(court)


def test_a_refused_sound_policy_still_returns_the_money(stage):
    court, run = stage

    class Strict(SimChain):
        def script_model(self, function, args):
            if function == "certify_code":
                self.vm.mock_llm(ADMISSION, json.dumps(
                    {"admissible": "no", "defect": "unjudgeable", "note": "too vague"}))
                return
            super().script_model(function, args)

    code, report = run(Strict(court), "--deploy")
    assert (code, report["verdict"]) == (3, "INCOMPLETE")
    assert failed(report) == [] and failed(report, "model")
    books = court.contract.get_accounting()
    assert books["liabilities"] == 0 == court.balance()
    assert court.contract.get_info()["case_total"] == 0


DEPOSITS = 8  # one per funding of credit in a full run


def test_a_lost_receipt_never_makes_the_script_pay_twice(stage):
    court, run = stage
    sim = SimChain(court, lose_receipt="deposit_credit")
    code, report = run(sim, "--deploy")
    assert code == 0 and failed(report) == [], failed(report)
    assert sim.count["deposit_credit"] == DEPOSITS
    assert_clean_end(court)


def test_a_transaction_that_may_still_be_pending_is_not_sent_again(stage):
    court, run = stage
    sim = SimChain(court, swallow="deposit_credit")
    code, report = run(sim, "--deploy")
    assert code == 1 and failed(report)
    assert sim.count["deposit_credit"] == 1, "waited for it, did not send a second one"


def test_a_call_that_was_not_seen_to_revert_does_not_pass_as_refused(stage):
    court, run = stage
    code, report = run(SimChain(court, mute_reverts=True), "--deploy")
    assert code == 1
    names = [item["name"] for item in failed(report)]
    assert names and all(name.startswith("rejected: ") for name in names), names


def test_lost_consensus_is_retried(stage):
    court, run = stage
    sim = SimChain(court, drop_first_model_calls=True)
    code, report = run(sim, "--deploy")
    assert code == 0 and failed(report) == [] and failed(report, "model") == [], failed(report)
    assert any(tx["outcome"] == NO_CONSENSUS for tx in report["transactions"])
    assert_clean_end(court)


@pytest.mark.parametrize("fail_after", [2, 7, 13, 19, 24, 29, 34, 39, 43, 47])
def test_an_interrupted_run_resumes_without_repeating_itself(stage, fail_after):
    court, run = stage
    sim = SimChain(court, fail_after=fail_after)
    code, _ = run(sim, "--deploy")
    assert code == 1, "the outage is reported"
    sim.fail_after = None
    state = json.loads((live_e2e.LIVE_DIR / "state.json").read_text())
    assert state["contract"]
    code, report = run(sim, "--resume")
    assert failed(report) == [], failed(report)
    assert code == 0
    assert_clean_end(court)


def test_check_only_reads_and_writes_nothing(stage):
    court, run = stage
    sim = SimChain(court)
    live_e2e.main(["--address", addr(court.vm._contract_address), "--check-only"],
                  chain_factory=lambda keys, **kwargs: sim)
    assert sim.writes == 0


def test_resume_without_a_run_is_refused(stage):
    court, _ = stage
    assert live_e2e.main(["--resume"], chain_factory=lambda keys, **kwargs: None) == 2


@pytest.mark.parametrize("receipt,outcome", [
    ({"lifecycle": {"state": "decided", "outcome": "accepted"},
      "consensus_data": {"leader_receipt": [{"execution_result": "SUCCESS"}]}}, OK),
    ({"lifecycle": {"state": "decided", "outcome": "accepted"},
      "tx_execution_result_name": "FINISHED_WITH_ERROR"}, REVERTED),
    ({"lifecycle": {"state": "finalized"},
      "consensus_data": {"leader_receipt": {"execution_result": "ERROR"}}}, REVERTED),
    ({"lifecycle": {"state": "decided", "outcome": "undetermined"},
      "consensus_data": {"leader_receipt": [{"execution_result": "SUCCESS"}]}}, NO_CONSENSUS),
    ({"lifecycle": {"state": "finalized"}, "result_name": "NO_MAJORITY"}, NO_CONSENSUS),
    ({"lifecycle": {"state": "decided", "outcome": "leader_timeout"}}, NO_CONSENSUS),
    ({"lifecycle": {"state": "canceled"}}, NO_CONSENSUS),
    ({}, "unknown"),
    ({"status_name": "UNDETERMINED",
      "consensus_data": {"leader_receipt": [{"execution_result": "SUCCESS"}]}}, NO_CONSENSUS),
    ({"status_name": "VALIDATORS_TIMEOUT"}, NO_CONSENSUS),
    ({"result_name": "DETERMINISTIC_VIOLATION",
      "consensus_data": {"leader_receipt": [{"execution_result": "SUCCESS"}]}}, NO_CONSENSUS),
    ({"result_name": "NONDET_DISAGREE"}, NO_CONSENSUS),
    ({"result_name": "TIMEOUT"}, NO_CONSENSUS),
    ({"status_name": "ACCEPTED", "result_name": "MAJORITY_AGREE",
      "tx_execution_result_name": "FINISHED_WITH_RETURN"}, OK),
])
def test_receipts_are_classified(receipt, outcome):
    assert classify(receipt)[0] == outcome


def test_the_deployed_address_is_found():
    wanted = "0x" + "ab" * 20
    assert find_contract_address({"data": {"contract_address": wanted}, "to_address": "0x" + "1" * 40}) == wanted
    assert find_contract_address({"a": [{"recipient": wanted}]}) == wanted
    assert find_contract_address({"recipient": "0x" + "0" * 40}) == ""


def offline_chain(monkeypatch):
    """The real client with pacing and back-off switched off."""
    chain = StudioChain({"alice": "0x" + "1" * 64}, contract="0x" + "ab" * 20)
    chain._pace = lambda: None
    monkeypatch.setattr("scripts.chain.time.sleep", lambda seconds: None)
    return chain


def test_deadlines_are_measured_on_the_nodes_clock(monkeypatch):
    chain = offline_chain(monkeypatch)

    class Reply(io.BytesIO):
        headers = {"Date": email.utils.formatdate(time.time() + 1000, usegmt=True)}

    monkeypatch.setattr("scripts.chain.urllib.request.urlopen",
                        lambda *args, **kwargs: Reply(b'{"result": "0xf22f"}'))
    assert 990 < chain.now() - time.time() < 1010


@pytest.mark.parametrize("nonce_now,sends", [(5, 2), (6, 1)])
def test_a_rate_limit_is_retried_only_if_nothing_left(monkeypatch, nonce_now, sends):
    chain = offline_chain(monkeypatch)
    chain._nonce = lambda actor: nonce_now
    calls = []

    def send():
        calls.append(1)
        if len(calls) == 1:
            raise RuntimeError("429 Too Many Requests")
        return "0xabc"

    if sends == 2:
        assert chain._submit_once("alice", "deposit_credit", 5, send) == "0xabc"
    else:
        with pytest.raises(RuntimeError):
            chain._submit_once("alice", "deposit_credit", 5, send)
    assert len(calls) == sends


@pytest.mark.parametrize("nonce_after,sent", [(7, False), (8, True)])
def test_a_failed_write_records_whether_it_left(monkeypatch, nonce_after, sent):
    chain = offline_chain(monkeypatch)
    nonces = iter([7, nonce_after])
    chain._nonce = lambda actor: next(nonces)

    class Client:
        def estimate_transaction_fees_for_write(self, **kwargs):
            return {}

        def write_contract(self, **kwargs):
            raise RuntimeError("connection reset")

    chain.client = Client()
    tx = chain.write("alice", "deposit_credit", [], value=1)
    assert (tx.outcome, tx.sent) == (UNKNOWN, sent)


def test_the_network_client_is_built_from_stored_keys(tmp_path, monkeypatch):
    """Constructing the real client needs no network: catches wrong SDK call signatures."""
    monkeypatch.setattr(live_e2e, "LIVE_DIR", tmp_path)
    keys = live_e2e.load_keys(("issuer", "alice"))
    assert keys == live_e2e.load_keys(("issuer", "alice")), "keys are created once"
    chain = StudioChain(keys, contract="0x" + "ab" * 20, leader_units=0, validator_units=400)
    assert re.fullmatch(r"0x[0-9a-fA-F]{40}", chain.address("alice"))
    assert chain._fee_options(True) == {"validatorTimeunitsAllocation": 400}
    assert chain._fee_options(False) is None
