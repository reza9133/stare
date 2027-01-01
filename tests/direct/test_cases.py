"""Filing, docketing, answering, deadlines and who may do what."""

import json

import pytest

from tests.direct.support import (
    BOND, CODE_ID, DOCKET, FACTS, MAX_AWARD, RESERVE, RULING_WINDOW, TRIAL, URL, WINDOW, addr,
    ruling,
)


def test_filing_locks_the_bond_and_commits_the_reserve(court):
    court.open_policy()
    number = court.file(amount=MAX_AWARD * 5)
    case = court.case(number)
    assert (case["status"], case["requested_wei"]) == ("filed", MAX_AWARD)
    assert court.code()["reserved_wei"] == MAX_AWARD + BOND
    assert court.contract.get_claimant_case(
        addr(court.issuer), CODE_ID, addr(court.alice)) == number
    court.check_books()


def test_who_may_file_and_how_often(court):
    court.publish()
    with court.vm.expect_revert("does not accept claims"):
        court.file()
    court.certify()
    with court.vm.expect_revert("cannot claim under its own policy"):
        court.file(court.issuer)
    court.file()
    with court.vm.expect_revert("already have an open case"):
        court.file()
    court.file(court.bob)


@pytest.mark.parametrize("override", [
    {"facts": "too short"}, {"facts": "x" * 1201}, {"amount": 10**14 - 1},
    {"url": "http://example.org/x"}, {"url": "https://127.0.0.1/x"},
    {"url": "https://localhost/x"}, {"url": "https://user@example.org/x"},
    {"url": "https://example.org/a b"}, {"url": "https://example.org/" + "a" * 300},
    {"url": "ftp://example.org"}, {"url": "https://[::1]/"},
])
def test_filing_limits(court, override):
    court.open_policy()
    with court.vm.expect_revert("[EXPECTED]"):
        court.file(**override)
    assert court.code()["reserved_wei"] == 0


def test_filing_needs_the_bond(court):
    court.open_policy()
    court.deposit(court.alice, BOND - 1)
    with court.vm.expect_revert("Insufficient available credit"):
        court.file(fund=False)


def test_the_reserve_can_never_be_overcommitted(court):
    court.open_policy(reserve=2 * (MAX_AWARD + BOND))
    court.file(court.alice)
    court.file(court.bob)
    with court.vm.expect_revert("cannot cover"):
        court.file(court.carol)
    court.check_books()


def test_the_commitment_follows_the_largest_remedy(court):
    articles = [{"pct": 30, "text": "A partial remedy of thirty percent applies in this case."}]
    court.open_policy(articles=articles)
    court.file(amount=MAX_AWARD)
    assert court.code()["reserved_wei"] == MAX_AWARD * 30 // 100 + BOND


def test_withdrawal_before_docketing(court):
    court.open_policy()
    number = court.file()
    court.vm.sender = court.issuer
    with court.vm.expect_revert("Only the claimant"):
        court.contract.withdraw_case(number)
    court.vm.sender = court.alice
    court.contract.withdraw_case(number)
    assert court.case(number)["status"] == "withdrawn"
    assert court.credit(court.alice) == BOND
    assert court.code()["reserved_wei"] == 0
    with court.vm.expect_revert("undocketed"):
        court.vm.sender = court.alice
        court.contract.withdraw_case(number)
    court.check_books()
    # A closed case no longer blocks a new one.
    second = court.file()
    court.docket(second)
    court.vm.sender = court.alice
    with court.vm.expect_revert("undocketed"):
        court.contract.withdraw_case(second)


def test_docketing_rules(court):
    court.open_policy()
    number = court.file()
    court.vm.mock_llm(DOCKET, json.dumps({"article": 2}))
    court.vm.sender = court.stranger
    with court.vm.expect_revert("Only the claimant or the issuer"):
        court.contract.docket_case(number)
    court.vm.sender = court.issuer
    court.contract.docket_case(number)
    case = court.case(number)
    assert (case["status"], case["article"]) == ("docketed", 2)
    assert case["answer_by"] == court.clock + WINDOW
    with court.vm.expect_revert("cannot be docketed"):
        court.contract.docket_case(number)


@pytest.mark.parametrize("article", [4, -1, "two", None, 1.5])
def test_an_impossible_article_is_not_docketed(court, article):
    court.open_policy()
    number = court.file()
    with court.vm.expect_revert("[LLM]"):
        court.docket(number, article)
    assert court.case(number)["status"] == "filed"


@pytest.mark.parametrize("article", ["2", "#2", 2.0])
def test_common_spellings_of_an_article_number_are_understood(court, article):
    court.open_policy()
    number = court.file()
    court.docket(number, article)
    assert court.case(number)["article"] == 2


def test_no_governing_article_is_a_rejection_without_case_law(court):
    court.open_policy()
    number = court.file()
    court.docket(number, 0)
    case = court.case(number)
    assert (case["status"], case["article"]) == ("ruled", 0)
    assert case["trial"]["verdict"] == "rejected" and case["trial"]["award_wei"] == 0
    court.forward(WINDOW)
    court.finalize(number)
    case = court.case(number)
    assert (case["status"], case["precedent_id"]) == ("final", 0)
    assert court.credit(court.alice) == BOND
    assert court.code()["rejected"] == 1
    court.check_books()


def test_the_answer_window(court):
    court.open_policy()
    number = court.file()
    court.vm.sender = court.issuer
    with court.vm.expect_revert("No answer can be filed now"):
        court.contract.answer_case(number, "An answer before docketing.")
    court.docket(number)
    with court.vm.expect_revert("Only the issuer"):
        court.answer(number, who=court.alice)
    with court.vm.expect_revert("Invalid answer"):
        court.answer(number, "short")
    court.vm.sender = court.issuer
    court.vm.mock_llm(TRIAL, ruling())
    with court.vm.expect_revert("may still answer"):
        court.contract.adjudicate(number)
    court.answer(number)
    with court.vm.expect_revert("No answer can be filed now"):
        court.answer(number, "A second answer is not allowed here.")


def test_without_an_answer_the_hearing_waits_for_the_window(court):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.forward(WINDOW)
    with court.vm.expect_revert("No answer can be filed now"):
        court.answer(number)
    court.adjudicate(number, caller=court.alice)
    assert court.case(number)["status"] == "ruled"
    assert court.case(number)["answer"] == ""


def test_strangers_cannot_spend_a_hearing(court):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.answer(number)
    with court.vm.expect_revert("Only the claimant or the issuer"):
        court.adjudicate(number, caller=court.stranger)
    court.adjudicate(number)
    with court.vm.expect_revert("not awaiting a ruling"):
        court.adjudicate(number)


def test_finalizing_waits_for_the_appeal_window(court):
    court.open_policy()
    number = court.to_ruling()
    court.forward(WINDOW - 1)
    with court.vm.expect_revert("cannot be finalized"):
        court.finalize(number)
    court.forward(1)
    court.finalize(number)
    with court.vm.expect_revert("cannot be finalized"):
        court.finalize(number)
    court.check_books()


def test_a_case_that_is_never_docketed_expires(court):
    court.open_policy()
    number = court.file()
    court.forward(RULING_WINDOW - 1)
    with court.vm.expect_revert("not expired"):
        court.expire(number)
    court.forward(1)
    with court.vm.expect_revert("cannot be docketed"):
        court.docket(number)
    court.expire(number)
    assert court.case(number)["status"] == "expired"
    assert court.credit(court.alice) == BOND
    assert court.code()["reserved_wei"] == 0
    with court.vm.expect_revert("not expired"):
        court.expire(number)
    court.check_books()


def test_a_docketed_case_that_is_never_heard_expires(court):
    court.open_policy()
    number = court.file()
    court.docket(number)
    court.forward(WINDOW + RULING_WINDOW - 1)
    with court.vm.expect_revert("not expired"):
        court.expire(number)
    court.forward(1)
    with court.vm.expect_revert("deadline passed"):
        court.adjudicate(number)
    court.expire(number)
    assert court.case(number)["status"] == "expired"
    court.check_books()


def test_case_pages_are_listed_newest_first(court):
    court.open_policy()
    numbers = [court.file(who) for who in (court.alice, court.bob, court.carol)]
    rows = court.contract.list_cases(addr(court.issuer), CODE_ID, 0, 2)
    assert [row["case_no"] for row in rows] == [numbers[2], numbers[1]]
    rows = court.contract.list_cases(addr(court.issuer), CODE_ID, 2, 2)
    assert [row["case_no"] for row in rows] == [numbers[0]]
    assert court.contract.list_cases(addr(court.issuer), CODE_ID, 3, 2) == []
    case = court.case(numbers[0])
    assert (case["facts"], case["evidence_url"], case["code_id"]) == (FACTS, URL, CODE_ID)
    assert case["trial"] is None and case["appeal"] is None
