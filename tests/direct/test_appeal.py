"""Who may appeal, what it costs, who keeps the stake, and lapsed appeals."""

import pytest

from tests.direct.support import (
    APPEAL, BOND, CODE_ID, MAX_AWARD, RESERVE, RULING_WINDOW, WINDOW, addr, ruling,
)


@pytest.mark.parametrize("article,answer,claimant_may,issuer_may", [
    (1, ruling("upheld"), False, True),
    (1, ruling("rejected"), True, False),
    (2, ruling("upheld"), True, True),
    (1, ruling("upheld", claimant="yes"), True, False),
    (1, ruling("rejected", issuer="yes"), True, True),
])
def test_only_a_side_that_did_not_get_everything_may_appeal(
        court, article, answer, claimant_may, issuer_may):
    court.open_policy()
    number = court.to_ruling(article=article, answer=answer)
    snapshot = court.vm.snapshot()
    for who, allowed in ((court.alice, claimant_may), (court.issuer, issuer_may)):
        if allowed:
            court.appeal(number, 1, who=who)
            assert court.case(number)["status"] == "appealed"
        else:
            with court.vm.expect_revert("entirely in your favour"):
                court.appeal(number, 1, who=who)
        court.vm.revert(snapshot)
        snapshot = court.vm.snapshot()


def test_appeal_rules(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    with court.vm.expect_revert("Only the claimant or the issuer"):
        court.appeal(number, who=court.stranger)
    for article in (0, 4):
        with court.vm.expect_revert("Invalid article number"):
            court.appeal(number, article)
    with court.vm.expect_revert("Invalid appeal argument"):
        court.appeal(number, argument="no")
    court.vm.sender = court.bob
    with court.vm.expect_revert("Only the claimant or the issuer"):
        court.contract.appeal(number, 1, "A long enough argument from a stranger.")
    spare = court.credit(court.alice)
    court.withdraw(court.alice)
    assert spare > 0
    with court.vm.expect_revert("Insufficient available credit"):
        court.appeal(number, fund=False)
    court.appeal(number)
    assert court.case(number)["appeal_bond_wei"] == 2 * BOND
    with court.vm.expect_revert("No appeal can be filed now"):
        court.appeal(number)
    court.forward(10 * WINDOW)
    with court.vm.expect_revert("cannot be finalized"):
        court.finalize(number)
    court.check_books()


def test_the_appeal_window_closes(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    court.forward(WINDOW)
    with court.vm.expect_revert("No appeal can be filed now"):
        court.appeal(number)


def test_reply_and_hearing_order(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    with court.vm.expect_revert("No reply is open"):
        court.reply(number)
    court.appeal(number)
    with court.vm.expect_revert("No reply is open"):
        court.reply(number, who=court.alice)
    with court.vm.expect_revert("Only the claimant or the issuer"):
        court.reply(number, who=court.stranger)
    with court.vm.expect_revert("may still reply"):
        court.hear(number)
    court.reply(number)
    with court.vm.expect_revert("No reply can be filed now"):
        court.reply(number, "One more reply after the first one.")
    with court.vm.expect_revert("Only the claimant or the issuer"):
        court.hear(number, caller=court.stranger)
    court.hear(number, caller=court.alice)
    assert court.case(number)["status"] == "final"
    with court.vm.expect_revert("no pending appeal"):
        court.hear(number)


def test_the_reply_window_closes(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    court.appeal(number)
    court.forward(WINDOW)
    with court.vm.expect_revert("No reply can be filed now"):
        court.reply(number)
    court.hear(number)


@pytest.mark.parametrize("first,appellant,second,won", [
    ("rejected", "alice", "upheld", True),
    ("rejected", "alice", "rejected", False),
    ("upheld", "issuer", "rejected", True),
    ("upheld", "issuer", "upheld", False),
])
def test_the_stake_goes_to_whoever_was_right(court, first, appellant, second, won):
    court.open_policy()
    number = court.to_ruling(answer=ruling(first))
    who = court.alice if appellant == "alice" else court.issuer
    court.appeal(number, 1, who=who)
    court.forward(WINDOW)
    court.hear(number, ruling(second))
    case = court.case(number)
    assert case["appeal_result"] == ("won" if won else "lost")
    award = MAX_AWARD if second == "upheld" else 0
    assert case["award_wei"] == award
    stake = 2 * BOND
    claimant = award + BOND
    issuer = 0
    if (appellant == "alice") == won:
        claimant += stake
    else:
        issuer += stake
    assert court.credit(court.alice) == claimant
    assert court.credit(court.issuer) == issuer
    assert court.code()["reserve_wei"] == RESERVE - award
    court.check_books()


def test_an_appeal_to_a_smaller_article_that_pays_more_than_nothing(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    court.appeal(number, 2)
    court.forward(WINDOW)
    court.hear(number, ruling(holding="Weak copyleft qualifies for half of the request."))
    case = court.case(number)
    assert case["appeal"]["article"] == 2 and case["award_wei"] == MAX_AWARD // 2
    assert case["appeal_result"] == "won"
    assert court.contract.get_precedent(1)["article"] == 2
    court.check_books()


def test_a_case_with_no_governing_article_can_still_be_appealed(court):
    court.open_policy()
    number = court.file()
    court.docket(number, 0)
    court.appeal(number, 1)
    court.forward(WINDOW)
    court.hear(number)
    assert court.case(number)["award_wei"] == MAX_AWARD
    prompt = next(text for text in court.vm.prompts if "[STARE:APPEAL]" in text)
    assert "Article 0, verdict rejected" in prompt
    court.check_books()


def test_a_manipulative_appeal_costs_the_bond_and_the_stake(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    court.appeal(number)
    court.forward(WINDOW)
    court.hear(number, ruling("upheld", claimant="yes"))
    case = court.case(number)
    assert case["appeal"]["verdict"] == "rejected" and case["appeal_result"] == "lost"
    assert court.credit(court.alice) == 0
    assert court.credit(court.issuer) == 2 * BOND
    assert case["precedent_id"] == 0
    court.check_books()


def test_the_bench_can_clear_a_wrong_manipulation_finding(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected", claimant="yes"))
    court.appeal(number)
    court.forward(WINDOW)
    court.hear(number)
    assert court.case(number)["appeal_result"] == "won"
    assert court.credit(court.alice) == MAX_AWARD + BOND + 2 * BOND


def test_an_unheard_appeal_lapses_and_the_first_ruling_stands(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling("rejected"))
    court.appeal(number)
    court.forward(WINDOW + RULING_WINDOW - 1)
    with court.vm.expect_revert("not expired"):
        court.expire(number)
    court.forward(1)
    with court.vm.expect_revert("deadline passed"):
        court.hear(number)
    court.expire(number)
    case = court.case(number)
    assert (case["status"], case["appeal_result"], case["appeal"]) == ("final", "lapsed", None)
    assert court.credit(court.alice) == BOND + 2 * BOND
    assert case["precedent_id"] == 1
    court.check_books()


def test_an_issuer_appeal_that_lapses_returns_its_stake(court):
    court.open_policy()
    number = court.to_ruling()
    court.appeal(number, 3, who=court.issuer)
    court.forward(WINDOW + RULING_WINDOW)
    court.expire(number)
    assert court.credit(court.issuer) == 2 * BOND
    assert court.credit(court.alice) == MAX_AWARD + BOND
    court.check_books()


def test_the_first_reasoning_never_reaches_the_bench_but_the_reviewed_holding_does(court):
    court.open_policy()
    number = court.to_ruling(answer=ruling(
        "rejected", holding="A missing license file defeats the claim.",
        reasoning="UNREVIEWED-REASONING-MARKER"))
    court.appeal(number)
    court.reply(number)
    court.vm.prompts.clear()
    court.hear(number)
    for prompt in court.vm.prompts:
        assert "UNREVIEWED-REASONING-MARKER" not in prompt
    bench = next(text for text in court.vm.prompts if "[STARE:APPEAL]" in text)
    assert "A missing license file defeats the claim." in bench
    assert "The first ruling read the article wrongly." in bench
    assert "The first ruling was correct and should stand." in bench
