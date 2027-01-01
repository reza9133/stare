"""The validator side of every non-deterministic block.

``run_validator`` executes the captured validator function against a leader result, with the
mocks standing in for what *this* validator's model and browser would see.
"""

import copy
import json

import pytest

from tests.direct.support import (
    ADMISSION, BOND, DOCKET, HOLDING, PAGE, REVIEW, TRIAL, WINDOW, certificate, ruling,
)

REASON = "The license here is materially different from the earlier one."


def agrees(vm, **kwargs):
    """A validator that raises counts as Disagree on the network."""
    try:
        return vm.run_validator(**kwargs)
    except Exception:  # noqa: BLE001
        return False


def leader_value(vm):
    return copy.deepcopy(vm._captured_validators[-1][0])


def test_admission(court):
    court.publish()
    court.certify()
    assert agrees(court.vm)
    court.vm.mock_llm(ADMISSION, certificate("yes", "none", "Worded differently, same answer."))
    assert agrees(court.vm)
    court.vm.mock_llm(ADMISSION, certificate("no", "contradiction"))
    assert not agrees(court.vm)
    court.vm.mock_llm(ADMISSION, "rubbish")
    assert not agrees(court.vm)
    court.vm.mock_llm(ADMISSION, certificate())
    assert not agrees(court.vm, leader_error=Exception("[LLM] malformed answer"))
    good = {"admissible": True, "defect": "none", "note": "ok"}
    assert agrees(court.vm, leader_result=good)
    for forged in (
        {**good, "extra": 1}, {**good, "defect": "contradiction"}, {**good, "admissible": "yes"},
        {**good, "note": "x" * 500}, {"admissible": True}, [True], True, None,
    ):
        assert not agrees(court.vm, leader_result=forged), forged


def test_docket(court):
    court.open_policy()
    number = court.file()
    court.docket(number, 1)
    assert agrees(court.vm)
    court.vm.mock_llm(DOCKET, json.dumps({"article": 2}))
    assert not agrees(court.vm)
    court.vm.mock_llm(DOCKET, json.dumps({"article": 1}))
    for forged in ({"article": 1, "extra": 0}, {"article": "1"}, {"article": 9}, {}, 1, None):
        assert not agrees(court.vm, leader_result=forged), forged


def ruled(court, answer=None, **kwargs):
    court.open_policy()
    number = court.file(**kwargs)
    court.docket(number)
    court.answer(number)
    court.adjudicate(number, answer)
    return number


def test_the_same_decision_in_other_words_is_accepted(court):
    ruled(court)
    court.vm.mock_llm(TRIAL, ruling(holding="Permissively licensed projects are eligible.",
                                    reasoning="Different wording entirely."))
    court.vm.prompts.clear()
    assert agrees(court.vm)
    review = next(text for text in court.vm.prompts if "[STARE:REVIEW]" in text)
    assert HOLDING in review, "the validator reviews the leader's holding, not its own"
    assert PAGE in review


@pytest.mark.parametrize("mine", [
    ruling("rejected"), ruling("upheld", claimant="yes"), ruling(issuer="yes"), "rubbish",
])
def test_a_different_decision_is_rejected(court, mine):
    ruled(court)
    court.vm.mock_llm(TRIAL, mine)
    assert not agrees(court.vm)


@pytest.mark.parametrize("verdict", ['{"acceptable": "no"}', "{}", "rubbish",
                                     '{"acceptable": "unsure"}'])
def test_a_holding_that_fails_review_is_rejected(court, verdict):
    ruled(court)
    court.vm.mock_llm(REVIEW, verdict)
    assert not agrees(court.vm)


def test_a_validator_that_sees_the_page_rejects_a_blind_leader(court):
    ruled(court)
    assert agrees(court.vm)
    blind = leader_value(court.vm)
    blind["evidence"] = "unavailable"
    assert not agrees(court.vm, leader_result=blind)
    court.vm._web_mocks.clear()  # now this validator cannot fetch the page
    assert not agrees(court.vm)
    assert agrees(court.vm, leader_result=blind)


def test_forged_leader_rulings_are_rejected(court):
    ruled(court)
    good = leader_value(court.vm)
    assert agrees(court.vm, leader_result=good)
    changes = [
        {"extra": "field"}, {"verdict": "UPHELD"}, {"claimant_flag": "no"},
        {"holding": "x" * 241}, {"holding": ""}, {"reasoning": "a\u200bb"},
        {"reasoning": "x" * 501}, {"evidence": "trust me"},
        {"relations": [{"precedent": 1, "relation": "follow", "reason": ""}]},
    ]
    for change in changes:
        assert not agrees(court.vm, leader_result={**good, **change}), change
    for key in good:
        partial = {name: value for name, value in good.items() if name != key}
        assert not agrees(court.vm, leader_result=partial), key
    for junk in (None, 1, "upheld", [good]):
        assert not agrees(court.vm, leader_result=junk)
    assert not agrees(court.vm, leader_error=Exception("boom"))


def test_an_upheld_ruling_under_an_exclusion_article_cannot_be_forged(court):
    court.open_policy()
    number = court.file()
    court.docket(number, 3)
    court.answer(number)
    court.adjudicate(number, ruling("rejected"))
    forged = leader_value(court.vm)
    forged["verdict"] = "upheld"
    assert not agrees(court.vm, leader_result=forged)


def test_the_consistency_rule_binds_the_leader(court):
    court.open_policy()
    court.decide()
    number = court.file(court.bob)
    court.docket(number, caller=court.bob)
    court.answer(number)
    court.adjudicate(number, ruling("rejected", [(1, "distinguish", REASON)]))
    good = leader_value(court.vm)
    assert agrees(court.vm, leader_result=good)
    review = [text for text in court.vm.prompts if "[STARE:REVIEW]" in text][-1]
    assert f"Stated ground to distinguish precedent 1: {REASON}" in review
    for relations in (
        [{"precedent": 1, "relation": "follow", "reason": ""}],
        [{"precedent": 1, "relation": "overrule", "reason": REASON}],
        [{"precedent": 1, "relation": "distinguish", "reason": ""}],
        [], [{"precedent": 2, "relation": "distinguish", "reason": REASON}],
    ):
        assert not agrees(court.vm, leader_result={**good, "relations": relations}), relations


def test_validators_must_agree_on_what_is_overruled(court):
    court.open_policy()
    court.decide()
    number = court.to_ruling(court.bob, answer=ruling(relations=[(1, "follow", "")]))
    court.appeal(number, 1, who=court.issuer)
    court.forward(WINDOW)
    overrule = ruling("rejected", [(1, "overrule", REASON)])
    court.hear(number, overrule)
    assert agrees(court.vm)
    court.vm.mock_llm(r"\[STARE:APPEAL\]", ruling("rejected", [(1, "distinguish", REASON)]))
    assert not agrees(court.vm), "overruling changes the law, so it is compared exactly"


def test_a_manipulation_finding_needs_no_review_but_needs_agreement(court):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.answer(number)
    court.adjudicate(number, ruling("rejected", claimant="yes"))
    court.vm.mock_llm(REVIEW, '{"acceptable": "no"}')
    assert agrees(court.vm)
    court.vm.mock_llm(TRIAL, ruling("rejected"))
    assert not agrees(court.vm)


def test_an_ordinary_ruling_cannot_be_passed_off_as_manipulation(court):
    ruled(court, ruling("rejected"))
    forged = leader_value(court.vm)
    forged.update(claimant_flag=True, holding="")
    assert not agrees(court.vm, leader_result=forged), "it would take the claimant's bond"
