"""Derived labels, bound defects, strict inputs and honest evidence."""

import random
import sys

import pytest

from tests.direct.support import (
    ADMISSION, BOND, CODE_ID, MAX_AWARD, RESERVE, WINDOW, certificate, ruling,
)
from tests.direct.test_validator import agrees, leader_value

REASON = "The license here is materially different from the earlier one."


def test_the_label_for_a_precedent_is_derived_not_chosen(court):
    court.open_policy()
    court.decide()
    number = court.decide(court.bob, answer=ruling(
        relations=[(1, "distinguish", "I would rather not lean on it.")]))
    assert court.case(number)["trial"]["relations"] == \
        [{"precedent": 1, "relation": "follow", "reason": ""}]
    assert court.contract.get_precedent(1)["follows"] == 1


def test_a_leader_cannot_flip_follow_to_distinguish(court):
    court.open_policy()
    court.decide()
    number = court.file(court.bob)
    court.docket(number, caller=court.bob)
    court.answer(number)
    court.adjudicate(number, ruling(relations=[(1, "follow", "")]))
    good = leader_value(court.vm)
    assert agrees(court.vm, leader_result=good)
    for reason in ("Facts differ in a way I merely assert.", ""):
        flipped = {**good, "relations": [
            {"precedent": 1, "relation": "distinguish", "reason": reason}]}
        assert not agrees(court.vm, leader_result=flipped)


def test_dead_law_cannot_be_dodged_by_calling_it_distinguished(court):
    court.open_policy()
    court.decide()
    stale = court.to_ruling(court.bob, answer=ruling(
        relations=[(1, "distinguish", "Not relying on it, honestly.")]))
    other = court.to_ruling(court.carol, answer=ruling(relations=[(1, "follow", "")]))
    court.appeal(other, 1, who=court.issuer)
    court.forward(WINDOW)
    court.hear(other, ruling("rejected", [(1, "overrule", REASON)],
                             holding="Without a readable license text a claim fails."))
    court.finalize(stale)
    assert court.case(stale)["status"] == "final"
    assert court.case(stale)["precedent_id"] == 0


def test_validators_must_agree_on_why_a_policy_is_refused(court):
    court.publish()
    court.certify(certificate("no", "contradiction"))
    prompt = next(text for text in court.vm.prompts if "[STARE:ADMISSION]" in text)
    assert "report the first in this order" in prompt
    assert agrees(court.vm)
    court.vm.mock_llm(ADMISSION, certificate("no", "unjudgeable"))
    assert not agrees(court.vm)
    court.vm.mock_llm(ADMISSION, certificate("no", "contradiction"))
    good = {"admissible": False, "defect": "contradiction", "note": "x"}
    assert agrees(court.vm, leader_result=good)
    for defect in ("unjudgeable", "instructs_adjudicator", "none", "made up"):
        assert not agrees(court.vm, leader_result={**good, "defect": defect}), defect


@pytest.mark.parametrize("extra", [
    '"claimant_flag": false', '"claimant_flag": true', '"issuer_flag": false',
])
def test_two_keys_for_one_finding_are_refused(court, extra):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.answer(number)
    with court.vm.expect_revert("two keys"):
        court.adjudicate(number, ruling()[:-1] + ", " + extra + "}")


@pytest.mark.parametrize("status,seen", [
    (200, "read"), (301, "read"), (403, "unavailable"), (404, "unavailable"),
    (500, "unavailable"),
])
def test_error_pages_are_not_evidence(court, status, seen):
    court.open_policy()
    court.vm.mock_web(r".*", {"status": status, "body": "404: Not Found, the MIT License"})
    number = court.to_ruling()
    assert court.case(number)["trial"]["evidence"] == seen


@pytest.mark.parametrize("url", [
    "https://printer.local/x", "https://db.internal/x", "https://app.localhost/x",
    "https://router.lan/x", "https://gateway.home.arpa/x", "https://localtest.me/x",
    "https://10.0.0.1.nip.io/x", "https://127-0-0-1.sslip.io/x", "https://a.lvh.me/x",
    "https://10.0.0.1.xip.io/x", "https://PRINTER.LOCAL/x", "https://example.org:8080/x",
    "https://example.org:22/x", "https://example.org:4430/x",
])
def test_internal_hosts_and_unusual_ports_are_refused(court, url):
    court.open_policy()
    with court.vm.expect_revert("Invalid evidence URL"):
        court.file(url=url)


@pytest.mark.parametrize("url", [
    "https://example.org:443/x", "https://localhost.example.org/x",
    "https://internal-docs.example.org/x", "https://unip.io.example.com",
])
def test_ordinary_hosts_are_still_accepted(court, url):
    court.open_policy()
    assert court.case(court.file(url=url))["evidence_url"] == url


def test_a_policy_cannot_be_admitted_without_its_reserve(court):
    court.publish()
    court.vm.sender = court.issuer
    court.contract.withdraw_reserve(CODE_ID, RESERVE - (MAX_AWARD + BOND) + 1)
    with court.vm.expect_revert("Top up the reserve"):
        court.certify()
    assert court.code()["status"] == "draft"
    court.vm.sender = court.issuer
    court.contract.top_up_reserve(CODE_ID, 1)
    court.certify()
    assert court.code()["status"] == "active"


@pytest.mark.parametrize("bad", [True, "5", -1, None])  # calldata cannot even carry floats
def test_numbers_must_really_be_numbers(court, bad):
    court.open_policy()
    for call in (
        lambda: court.file(amount=bad),
        lambda: court.contract.get_case(bad),
        lambda: court.contract.list_codes(bad, 5),
        lambda: court.publish(code_id="n", max_award=bad, fund=False),
        lambda: court.publish(code_id="n", answer_window=bad, fund=False),
    ):
        with court.vm.expect_revert("whole number"):
            call()


def test_joiners_survive_inside_words_but_cannot_split_them(court):
    court.open_policy()
    persian = "\u0645\u06cc\u200c\u0634\u0648\u062f"  # a word that needs its joiner
    number = court.file(facts=f"A claim with the word {persian} and plain te\u200cxt in it.")
    facts = court.case(number)["facts"]
    assert persian in facts and "plain text" in facts


def test_cleaning_twice_changes_nothing(court):
    """Validators compare canonical forms, so cleaning and cutting must be idempotent."""
    module = sys.modules[type(court.contract).__module__]
    alphabet = ["a", "_", " ", "\t", "\u200c", "\u200d", "\u200b", "\u2003", "\u00a0",
                "\u0645", "\u0634", "\x00", "\u202e", "\U0001f468", "\ufe0f"]
    rng = random.Random(7)
    for _ in range(20000):
        text = "".join(rng.choice(alphabet) for _ in range(rng.randrange(0, 14)))
        once = module._clean(text)
        assert module._clean(once) == once, repr(text)
        cut = module._clip(text, rng.randrange(0, 10))
        assert module._clip(cut, 100) == cut == module._clean(cut), repr(text)


def test_solvency_notices_one_missing_wei(court):
    court.open_policy()
    court.file()
    assert court.contract.get_accounting()["solvent"] is True
    court.vm._balances[court._key()] -= 1
    assert court.contract.get_accounting()["solvent"] is False
