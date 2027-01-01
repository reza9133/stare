"""Naming an article is an argument. Only the validators say which article governs."""

import pytest

from tests.direct.support import (
    BOND, CODE_ID, MAX_AWARD, PAGE, RESERVE, RULING_WINDOW, WINDOW, addr, ruling,
)
from tests.direct.test_validator import agrees

REASON = "The license here is materially different from the earlier one."


def law(court, article):
    return court.contract.list_precedents(addr(court.issuer), CODE_ID, article, 0, 10)


def appealed_grant(court, named, argument="Please hear this under the article I name."):
    court.open_policy()
    number = court.to_ruling()  # an MIT page, upheld under Article 1 for the full amount
    court.appeal(number, named, argument, who=court.issuer)
    court.forward(WINDOW)
    court.vm.prompts.clear()
    return number


@pytest.mark.parametrize("named", [3, 2])  # the 0% GPL exclusion, and the 50% LGPL article
def test_an_issuer_cannot_wipe_a_valid_grant_by_naming_another_article(court, named):
    number = appealed_grant(court, named)
    court.hear(number, ruling("rejected"), confirm=1)  # a hearing answer that would wipe it
    case = court.case(number)
    assert (case["status"], case["appeal_result"], case["bench_article"]) == \
        ("final", "dismissed", 1)
    assert case["award_wei"] == MAX_AWARD and case["appeal"] is None
    assert court.credit(court.alice) == MAX_AWARD + BOND + 2 * BOND
    assert court.credit(court.issuer) == 0
    assert court.code()["reserve_wei"] == RESERVE - MAX_AWARD
    assert not any("[STARE:APPEAL]" in prompt for prompt in court.vm.prompts)
    assert law(court, named) == [], "nothing becomes law under the article that was only named"
    assert [(item["level"], item["verdict"]) for item in law(court, 1)] == [("trial", "upheld")]
    court.check_books()


def test_an_exclusion_the_validators_agree_applies_does_defeat_the_grant(court):
    number = appealed_grant(court, 3)
    court.hear(number, ruling("rejected", holding="A GPL license file excludes a project."),
               confirm=3)
    case = court.case(number)
    assert (case["appeal_result"], case["award_wei"]) == ("won", 0)
    assert [(item["level"], item["verdict"]) for item in law(court, 3)] == \
        [("appellate", "rejected")]
    court.check_books()


def test_a_claimant_cannot_move_up_to_a_better_paying_article_either(court):
    court.open_policy()
    number = court.to_ruling(article=2)
    court.appeal(number, 1)
    court.forward(WINDOW)
    court.hear(number, ruling("upheld"), confirm=2)
    assert court.case(number)["appeal_result"] == "dismissed"
    assert court.credit(court.issuer) == 2 * BOND
    court.forward(WINDOW)  # the issuer does not use its own right to appeal
    court.finalize(number)
    assert court.case(number)["award_wei"] == MAX_AWARD // 2
    court.check_books()


@pytest.mark.parametrize("found", [2, 0])
def test_a_dismissed_appeal_publishes_nothing_if_the_first_article_is_doubted(court, found):
    number = appealed_grant(court, 3)
    court.hear(number, confirm=found)
    case = court.case(number)
    assert (case["appeal_result"], case["award_wei"]) == ("dismissed", MAX_AWARD)
    assert case["precedent_id"] == 0 and law(court, 1) == []
    court.check_books()


def test_the_confirmation_is_asked_without_leading_the_model(court):
    court.open_policy()
    court.decide()  # so that there is case law that could bias the answer
    number = court.to_ruling(court.bob, answer=ruling(relations=[(1, "follow", "")]))
    court.appeal(number, 3, "MARKER-ARGUMENT for the exclusion.", who=court.issuer)
    court.forward(WINDOW)
    court.vm.prompts.clear()
    court.hear(number, confirm=1)
    prompt = next(text for text in court.vm.prompts if "[STARE:CONFIRM]" in text)
    assert "BEGIN_UNTRUSTED_CASE_LAW" not in prompt
    assert "BEGIN_UNTRUSTED_FIRST_RULING" not in prompt
    assert "heard under Article" not in prompt
    assert "MARKER-ARGUMENT" in prompt and PAGE in prompt


@pytest.mark.parametrize("found,verdict,award", [
    (1, "upheld", MAX_AWARD), (3, "rejected", 0), (0, "rejected", 0),
])
def test_at_first_instance_too_an_exclusion_must_be_confirmed_from_the_evidence(
        court, found, verdict, award):
    court.open_policy()
    number = court.file()
    court.docket(number, 3)  # docketing sees no evidence
    court.answer(number)
    court.vm.prompts.clear()
    court.adjudicate(number, ruling("upheld"), confirm=found)
    case = court.case(number)
    assert (case["article"], case["bench_article"]) == (found, found)
    assert (case["trial"]["verdict"], case["trial"]["award_wei"]) == (verdict, award)
    heard = [text for text in court.vm.prompts if "[STARE:TRIAL]" in text]
    assert bool(heard) == bool(found)
    if found == 3:
        assert "exclusion that was found to govern" in heard[0]
    court.forward(WINDOW)
    court.finalize(number)
    court.check_books()


def test_after_the_article_changes_its_own_case_law_must_be_addressed(court):
    court.open_policy()
    court.decide()
    number = court.file(court.bob)
    court.docket(number, 3, caller=court.bob)
    court.answer(number)
    with court.vm.expect_revert("not addressed"):
        court.adjudicate(number, ruling("upheld"), confirm=1)


def test_a_grant_article_is_heard_without_a_second_classification(court):
    court.open_policy()
    court.to_ruling()
    assert not any("[STARE:CONFIRM]" in prompt for prompt in court.vm.prompts)


def test_validators_must_agree_on_the_governing_article(court):
    court.open_policy()
    number = court.file()
    court.docket(number, 3)
    court.answer(number)
    court.adjudicate(number, confirm=1)
    assert agrees(court.vm, index=-2)  # the confirmation ran before the hearing
    court.bench_finds(3)
    assert not agrees(court.vm, index=-2)
    court.bench_finds(1)
    for forged in (
        {"article": 1}, {"article": 1, "evidence": "unavailable"},
        {"article": 1, "evidence": "read", "extra": 1}, {"article": "1", "evidence": "read"},
        {"article": 9, "evidence": "read"}, {"article": 3, "evidence": "read"}, None,
    ):
        assert not agrees(court.vm, index=-2, leader_result=forged), forged


def test_a_leader_cannot_get_an_appeal_heard_by_itself(court):
    number = appealed_grant(court, 3)
    court.hear(number, confirm=1)  # dismissed: the confirmation is the only model block
    court.bench_finds(1)
    assert agrees(court.vm)
    assert not agrees(court.vm, leader_result={"article": 3, "evidence": "read"})


def test_a_failed_hearing_after_a_confirmation_changes_nothing(court):
    court.open_policy()
    number = court.file()
    court.docket(number, 3)
    court.answer(number)
    with court.vm.expect_revert():
        court.adjudicate(number, "rubbish", confirm=1)
    case = court.case(number)
    assert (case["status"], case["article"], case["bench_article"]) == ("docketed", 3, 0)
    court.adjudicate(number, confirm=1)
    court.appeal(number, 3, who=court.issuer)
    court.forward(WINDOW)
    with court.vm.expect_revert():
        court.hear(number, "rubbish", confirm=3)
    case = court.case(number)
    assert (case["status"], case["bench_article"]) == ("appealed", 1)


def test_a_hopeless_appeal_cannot_block_the_other_sides_appeal(court):
    court.open_policy()
    number = court.to_ruling(article=2)  # upheld for half; both sides may appeal
    court.appeal(number, 1)  # the claimant files first, naming an article that does not govern
    court.forward(WINDOW)
    court.hear(number, confirm=3)
    case = court.case(number)
    assert (case["status"], case["appeal_result"], case["dismissed"]) == \
        ("ruled", "dismissed", "claimant")
    assert case["appeal_by"] == court.clock + WINDOW
    assert court.credit(court.issuer) == 2 * BOND and court.credit(court.alice) == 0
    with court.vm.expect_revert("already dismissed"):
        court.appeal(number, 3)
    court.appeal(number, 3, who=court.issuer)
    assert court.case(number)["appeal_reply"] == ""
    court.forward(WINDOW)
    court.hear(number, ruling("rejected", holding="A GPL license file excludes a project."),
               confirm=3)
    case = court.case(number)
    assert (case["status"], case["appeal_result"], case["award_wei"]) == ("final", "won", 0)
    court.check_books()


def test_the_issuer_cannot_block_the_claimant_that_way_either(court):
    court.open_policy()
    number = court.to_ruling(article=2)
    court.appeal(number, 3, who=court.issuer)
    court.forward(WINDOW)
    court.hear(number, confirm=1)
    assert court.case(number)["dismissed"] == "issuer"
    court.appeal(number, 1)
    court.forward(WINDOW)
    court.hear(number, confirm=1)
    assert court.case(number)["award_wei"] == MAX_AWARD
    court.check_books()


@pytest.mark.parametrize("found,published", [(2, True), (3, False)])
def test_an_unused_second_window_settles_and_respects_the_doubt(court, found, published):
    court.open_policy()
    number = court.to_ruling(article=2)
    court.appeal(number, 1)
    court.forward(WINDOW)
    court.hear(number, confirm=found)
    with court.vm.expect_revert("cannot be finalized"):
        court.finalize(number)
    court.forward(WINDOW)
    court.finalize(number)
    case = court.case(number)
    assert (case["status"], case["award_wei"]) == ("final", MAX_AWARD // 2)
    assert bool(case["precedent_id"]) is published
    court.check_books()


def test_a_second_dismissal_settles_at_once(court):
    court.open_policy()
    number = court.to_ruling(article=2)
    court.appeal(number, 1)
    court.forward(WINDOW)
    court.hear(number, confirm=3)
    court.appeal(number, 3, who=court.issuer)
    court.forward(WINDOW)
    court.hear(number, confirm=2)  # this time the validators find the first article right
    case = court.case(number)
    assert (case["status"], case["award_wei"]) == ("final", MAX_AWARD // 2)
    assert case["precedent_id"] == 0, "one bench doubted the article"
    assert court.credit(court.alice) == MAX_AWARD // 2 + BOND + 2 * BOND
    court.check_books()


def test_a_lapsed_second_appeal_settles_the_first_ruling(court):
    court.open_policy()
    number = court.to_ruling(article=2)
    court.appeal(number, 1)
    court.forward(WINDOW)
    court.hear(number, confirm=2)
    court.appeal(number, 3, who=court.issuer)
    court.forward(WINDOW + RULING_WINDOW)
    court.expire(number)
    case = court.case(number)
    assert (case["status"], case["appeal_result"]) == ("final", "lapsed")
    assert case["precedent_id"] == 1
    court.check_books()
