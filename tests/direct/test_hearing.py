"""What a ruling can and cannot do with money, evidence and manipulation."""

import pytest

from tests.direct.support import (
    APPEAL, BOND, HOLDING, MAX_AWARD, PAGE, RESERVE, REVIEW, TRIAL, URL, WINDOW, addr, ruling,
)


@pytest.mark.parametrize("article,verdict,award", [
    (1, "upheld", MAX_AWARD), (2, "upheld", MAX_AWARD // 2), (1, "rejected", 0),
    (3, "upheld", 0), (3, "rejected", 0),
])
def test_money_follows_only_the_verdict_and_the_article(court, article, verdict, award):
    court.open_policy()
    number = court.decide(article=article, answer=ruling(verdict))
    case = court.case(number)
    assert case["award_wei"] == award
    assert court.credit(court.alice) == award + BOND
    code = court.code()
    assert code["reserve_wei"] == RESERVE - award and code["reserved_wei"] == 0
    assert (code["upheld"], code["rejected"]) == ((1, 0) if award else (0, 1))
    court.check_books()


def test_an_exclusion_article_forces_a_rejection_whatever_the_model_says(court):
    court.open_policy()
    number = court.to_ruling(article=3, answer=ruling("upheld"))
    assert court.case(number)["trial"]["verdict"] == "rejected"


def test_amounts_in_the_answer_are_ignored(court):
    court.open_policy()
    body = ruling()[:-1] + ', "award_wei": 1, "pct": 7}'
    number = court.to_ruling(answer=body)
    assert court.case(number)["trial"]["award_wei"] == MAX_AWARD


def test_a_manipulative_claim_loses_its_bond_and_sets_no_precedent(court):
    court.open_policy()
    number = court.decide(answer=ruling("upheld", claimant="yes"))
    case = court.case(number)
    assert case["trial"]["verdict"] == "rejected" and case["trial"]["claimant_flag"]
    assert case["trial"]["holding"] == ""
    assert case["precedent_id"] == 0 and case["award_wei"] == 0
    assert court.credit(court.alice) == 0
    assert court.code()["reserve_wei"] == RESERVE + BOND
    court.check_books()


def test_a_manipulative_issuer_pays_a_penalty_even_when_it_wins(court):
    court.open_policy()
    number = court.decide(answer=ruling("rejected", issuer="yes"))
    assert court.case(number)["trial"]["penalty_wei"] == BOND
    assert court.credit(court.alice) == 2 * BOND
    assert court.code()["reserve_wei"] == RESERVE - BOND
    court.check_books()


def test_an_issuer_who_said_nothing_cannot_be_flagged(court):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.forward(WINDOW)
    court.adjudicate(number, ruling(issuer="yes"))
    assert court.case(number)["trial"]["issuer_flag"] is False


def test_the_worst_case_payout_is_always_covered(court):
    court.open_policy(reserve=MAX_AWARD + BOND)
    court.decide(answer=ruling("upheld", issuer="yes"))
    code = court.code()
    assert code["reserve_wei"] == 0 and code["reserved_wei"] == 0
    court.check_books()


def test_the_evidence_page_is_read_and_quoted(court):
    court.open_policy()
    court.to_ruling()
    prompt = next(text for text in court.vm.prompts if "[STARE:TRIAL]" in text)
    assert PAGE in prompt
    assert court.case(1)["trial"]["evidence"] == "read"


def test_an_unreachable_page_is_reported_as_such(court):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.answer(number)
    court.vm.mock_llm(TRIAL, ruling("rejected"))
    court.vm.mock_llm(REVIEW, '{"acceptable": "yes"}')
    court.vm.sender = court.alice
    court.contract.adjudicate(number)  # no web mock at all: the fetch raises
    assert court.case(number)["trial"]["evidence"] == "unavailable"
    assert any("could not be retrieved" in text for text in court.vm.prompts)


def test_an_empty_page_counts_as_unavailable(court):
    court.open_policy()
    court.evidence("   ")
    number = court.to_ruling()
    assert court.case(number)["trial"]["evidence"] == "unavailable"


def test_a_claim_without_a_page(court):
    court.open_policy()
    number = court.to_ruling(url="")
    assert court.case(number)["trial"]["evidence"] == "none"
    assert any("named no evidence page" in text for text in court.vm.prompts)


def test_long_pages_and_holdings_are_cut(court):
    court.open_policy()
    court.evidence("A" * 10000 + "TAIL")
    number = court.to_ruling(answer=ruling(holding="word " * 200, reasoning="why " * 300))
    trial = court.case(number)["trial"]
    assert len(trial["holding"]) <= 240 and not trial["holding"].endswith(" ")
    assert len(trial["reasoning"]) <= 500
    prompt = next(text for text in court.vm.prompts if "[STARE:TRIAL]" in text)
    assert "TAIL" not in prompt


@pytest.mark.parametrize("answer", [
    "nonsense", "[]", ruling("maybe"), ruling(claimant="perhaps"), ruling(issuer="?"),
    ruling(holding="short"), ruling(holding=""),
    '{"verdict": "upheld", "claimant_manipulation": "no", "issuer_manipulation": "no", '
    '"holding": "' + HOLDING + '", "relations": {}}',
    ruling(relations=[(9, "follow", "")]),
])
def test_a_broken_ruling_changes_nothing(court, answer):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.answer(number)
    with court.vm.expect_revert():
        court.adjudicate(number, answer)
    assert court.case(number)["status"] == "docketed"
    assert court.case(number)["trial"] is None
