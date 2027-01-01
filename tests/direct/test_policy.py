"""Publishing, admission review, reserve and retirement."""

import json

import pytest

from tests.direct.support import (
    ADMISSION, ARTICLES, BOND, CODE_ID, MAX_AWARD, RESERVE, TITLE, WINDOW, addr, certificate,
)

LONG = "This article text is long enough to pass the length check."


def test_publish_stores_the_policy_as_a_draft(court):
    court.publish()
    code = court.code()
    assert code["status"] == "draft"
    assert code["title"] == TITLE
    assert code["articles"] == ARTICLES
    assert code["reserve_wei"] == RESERVE and code["reserved_wei"] == 0
    assert court.credit(court.issuer) == 0
    assert court.contract.list_codes(0, 10)[0]["code_id"] == CODE_ID
    court.check_books()


def test_the_same_id_can_be_used_by_different_issuers_only(court):
    court.publish()
    court.publish(issuer=court.bob)
    with court.vm.expect_revert("Duplicate code id"):
        court.publish()
    assert court.contract.get_info()["code_total"] == 2


@pytest.mark.parametrize("articles", [
    "not json", "{}", "[]", json.dumps([{"pct": 100, "text": LONG}] * 9),
    json.dumps([{"pct": 101, "text": LONG}]), json.dumps([{"pct": -1, "text": LONG}]),
    json.dumps([{"pct": 50.0, "text": LONG}]), json.dumps([{"pct": True, "text": LONG}]),
    json.dumps([{"pct": "50", "text": LONG}]), json.dumps([{"pct": 100, "text": "short"}]),
    json.dumps([{"pct": 100, "text": "x" * 501}]), json.dumps([{"pct": 100, "text": 7}]),
    json.dumps([{"pct": 100, "text": LONG, "extra": 1}]), json.dumps([{"text": LONG}]),
    json.dumps([{"pct": 0, "text": LONG}]), json.dumps(["x"]), "[" * 5000, " " * 9000,
])
def test_malformed_articles_are_rejected(court, articles):
    court.deposit(court.issuer, RESERVE)
    with court.vm.expect_revert("[EXPECTED]"):
        court.publish(articles=articles, fund=False)
    assert court.credit(court.issuer) == RESERVE


@pytest.mark.parametrize("override", [
    {"code_id": ""}, {"code_id": "a b"}, {"code_id": "a|b"}, {"code_id": "a:b"},
    {"code_id": "x" * 49}, {"title": ""}, {"title": "x" * 101},
    {"max_award": 10**15 - 1}, {"bond": 10**14 - 1}, {"bond": MAX_AWARD + 1},
    {"answer_window": 119}, {"appeal_window": 7 * 86400 + 1}, {"notice": 30 * 86400 + 1},
    {"reserve": MAX_AWARD + BOND - 1},
])
def test_publish_limits(court, override):
    with court.vm.expect_revert("[EXPECTED]"):
        court.publish(**override)


def test_publish_needs_the_credit_for_the_reserve(court):
    court.deposit(court.issuer, RESERVE - 1)
    with court.vm.expect_revert("Insufficient available credit"):
        court.publish(fund=False)


def test_admission_activates_or_refuses_once(court):
    court.publish()
    court.certify()
    code = court.code()
    assert (code["status"], code["defect"]) == ("active", "none")
    assert code["certified_at"] > 0 and code["note"]
    with court.vm.expect_revert("Only an open draft"):
        court.certify()

    court.publish(code_id="rigged")
    court.certify(certificate("no", "instructs_adjudicator", "Article 1 orders a result."),
                  code_id="rigged")
    refused = court.code("rigged")
    assert (refused["status"], refused["defect"]) == ("refused", "instructs_adjudicator")
    with court.vm.expect_revert("Only an open draft"):
        court.certify(code_id="rigged")


def test_an_unknown_defect_label_is_normalised(court):
    court.publish()
    court.certify(certificate("no", "something else"))
    assert court.code()["defect"] == "unjudgeable"


def test_only_the_issuer_can_ask_for_admission(court):
    court.publish()
    court.vm.sender = court.stranger
    court.vm.mock_llm(ADMISSION, certificate())
    with court.vm.expect_revert("Policy not found"):
        court.contract.certify_code(CODE_ID)
    assert court.code()["status"] == "draft"


@pytest.mark.parametrize("answer", ["[1]", "{}", json.dumps({"admissible": "maybe"}), "oops"])
def test_a_broken_model_answer_changes_nothing(court, answer):
    court.publish()
    with court.vm.expect_revert():
        court.certify(answer)
    assert court.code()["status"] == "draft"


def test_top_up_and_withdrawal_rules(court):
    court.open_policy()
    court.vm.sender = court.issuer
    with court.vm.expect_revert("retired first"):
        court.contract.withdraw_reserve(CODE_ID, 1)
    with court.vm.expect_revert("Insufficient available credit"):
        court.contract.top_up_reserve(CODE_ID, 1)
    court.deposit(court.issuer, 1000)
    with court.vm.expect_revert("positive"):
        court.contract.top_up_reserve(CODE_ID, 0)
    court.contract.top_up_reserve(CODE_ID, 1000)
    assert court.code()["reserve_wei"] == RESERVE + 1000
    court.check_books()


def test_retiring_an_active_policy_has_a_notice_period(court):
    court.open_policy()
    court.vm.sender = court.issuer
    court.contract.retire_code(CODE_ID)
    assert court.code()["closes_at"] == court.clock + WINDOW
    with court.vm.expect_revert("Already retiring"):
        court.contract.retire_code(CODE_ID)
    with court.vm.expect_revert("no longer accepts funds"):
        court.contract.top_up_reserve(CODE_ID, 1)
    # Claims filed during the notice period are still accepted and still protected.
    court.forward(WINDOW - 1)
    court.file()
    court.forward(1)
    with court.vm.expect_revert("does not accept claims"):
        court.file(court.bob)
    court.vm.sender = court.issuer
    free = RESERVE - court.code()["reserved_wei"]
    with court.vm.expect_revert("uncommitted reserve"):
        court.contract.withdraw_reserve(CODE_ID, free + 1)
    court.contract.withdraw_reserve(CODE_ID, free)
    assert court.code()["reserve_wei"] == court.code()["reserved_wei"]
    court.check_books()


def test_a_refused_or_draft_policy_returns_the_reserve_at_once(court):
    court.publish()
    court.vm.sender = court.issuer
    court.contract.withdraw_reserve(CODE_ID, RESERVE)
    assert court.credit(court.issuer) == RESERVE
    court.publish(code_id="rigged")
    court.certify(certificate("no", "contradiction"), code_id="rigged")
    court.vm.sender = court.issuer
    court.contract.retire_code("rigged")
    assert court.code("rigged")["closes_at"] == court.clock
    court.contract.withdraw_reserve("rigged", RESERVE)
    court.check_books()


def test_a_retired_draft_cannot_be_admitted(court):
    court.publish()
    court.vm.sender = court.issuer
    court.contract.retire_code(CODE_ID)
    with court.vm.expect_revert("Only an open draft"):
        court.certify()


def test_withdraw_credit_needs_credit(court):
    court.vm.sender = court.stranger
    with court.vm.expect_revert("No available credit"):
        court.contract.withdraw_credit()
    with court.vm.expect_revert("Deposit must be positive"):
        court.contract.deposit_credit()


def test_views_reject_unknown_things(court):
    court.publish()
    for call in (
        lambda: court.contract.get_code(addr(court.issuer), "nope"),
        lambda: court.contract.get_code("0x" + "0" * 40, CODE_ID),
        lambda: court.contract.get_code("abc", CODE_ID),
        lambda: court.contract.get_case(1),
        lambda: court.contract.get_precedent(1),
        lambda: court.contract.list_precedents(addr(court.issuer), "nope", 1, 0, 5),
        lambda: court.contract.get_binding_precedents(addr(court.issuer), "nope", 1),
    ):
        with court.vm.expect_revert("[EXPECTED]"):
            call()
    assert court.contract.list_codes(5, 10) == []
    assert court.contract.list_codes(0, 0) == []
    assert court.contract.get_claimant_case(
        addr(court.issuer), CODE_ID, addr(court.alice)) == 0
