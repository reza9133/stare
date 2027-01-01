"""Case law: what becomes binding, what a later hearing must do with it, and overruling."""

import pytest

from tests.direct.support import (
    CODE_ID, TRIAL, WINDOW, addr, ruling,
)

REASON = "The license here is materially different from the earlier one."


def binding(court, article=1):
    return court.contract.get_binding_precedents(addr(court.issuer), CODE_ID, article)


def test_an_unfinished_ruling_binds_nobody(court):
    court.open_policy()
    number = court.to_ruling()
    assert binding(court) == []
    court.forward(WINDOW)
    court.finalize(number)
    assert [item["id"] for item in binding(court)] == [1]
    precedent = court.contract.get_precedent(1)
    assert (precedent["level"], precedent["verdict"], precedent["case_no"]) == \
        ("trial", "upheld", number)


def test_the_contract_hands_the_case_law_of_the_docketed_article_to_the_hearing(court):
    court.open_policy()
    court.decide(answer=ruling(holding="Permissive licenses qualify under article one."))
    court.decide(court.bob, article=2,
                 answer=ruling(holding="Weak copyleft qualifies for half under article two."))
    court.vm.prompts.clear()
    court.to_ruling(court.carol, answer=ruling(relations=[(1, "follow", "")]))
    prompt = next(text for text in court.vm.prompts if "[STARE:TRIAL]" in text)
    assert "Permissive licenses qualify under article one." in prompt
    assert "Weak copyleft qualifies" not in prompt
    assert "(ids: [1])" in prompt


@pytest.mark.parametrize("relations,why", [
    ([], "not addressed"),
    ([(1, "follow", "")], "contradicts"),
    ([(1, "distinguish", "")], "without a reason"),
    ([(1, "distinguish", "short")], "without a reason"),
    ([(1, "overrule", REASON)], "relation"),
    ([(1, "ignore", REASON)], "relation"),
    ([(1, "distinguish", REASON), (1, "distinguish", REASON)], "relations"),
])
def test_a_ruling_that_departs_from_precedent_improperly_is_refused(court, relations, why):
    court.open_policy()
    court.decide()
    number = court.file(court.bob)
    court.docket(number, caller=court.bob)
    court.answer(number)
    with court.vm.expect_revert(why):
        court.adjudicate(number, ruling("rejected", relations))
    assert court.case(number)["status"] == "docketed"


def test_following_counts_and_distinguishing_is_recorded(court):
    court.open_policy()
    court.decide()
    second = court.decide(court.bob, answer=ruling(relations=[(1, "follow", "")]))
    assert court.contract.get_precedent(1)["follows"] == 1
    third = court.decide(court.carol, answer=ruling(
        "rejected", [(2, "distinguish", REASON), (1, "distinguish", REASON)],
        holding="A file that grants no license at all does not qualify."))
    stored = court.case(third)["trial"]["relations"]
    assert [item["precedent"] for item in stored] == [2, 1]
    assert all(item["reason"] == REASON for item in stored)
    assert [item["id"] for item in binding(court)] == [3, 2, 1]
    assert court.case(second)["precedent_id"] == 2


def test_only_the_appellate_bench_can_overrule(court):
    court.open_policy()
    court.decide()
    number = court.to_ruling(court.bob, answer=ruling(relations=[(1, "follow", "")]))
    court.appeal(number, 1, who=court.issuer)
    court.forward(WINDOW)
    court.hear(number, ruling(
        "rejected", [(1, "overrule", "The earlier ruling never checked the license text.")],
        holding="A license claim without a readable license text does not qualify."))
    old = court.contract.get_precedent(1)
    assert old["overruled_by"] == 2
    assert [item["id"] for item in binding(court)] == [2]
    assert court.contract.get_precedent(2)["level"] == "appellate"
    assert court.code()["overruled_count"] == 1
    listed = court.contract.list_precedents(addr(court.issuer), CODE_ID, 1, 0, 10)
    assert [item["precedent_id"] for item in listed] == [2, 1]


def test_appellate_holdings_are_heard_first_and_the_list_is_capped(court):
    court.open_policy()
    number = court.to_ruling(court.alice)
    court.appeal(number, 1, who=court.issuer)
    court.reply(number, who=court.alice)
    court.hear(number, ruling(holding="The appellate statement of the first rule applies."))
    earlier = [1]
    for claimant in (court.bob, court.carol, court.stranger, court.actors[5], court.actors[6]):
        relations = [(item["id"], "follow", "") for item in binding(court)]
        court.decide(claimant, answer=ruling(relations=relations))
        earlier.append(len(earlier) + 1)
    ids = [item["id"] for item in binding(court)]
    assert ids == [1, 6, 5, 4], "the appellate holding first, then the newest trial ones"


def test_a_trial_holding_resting_on_overruled_law_is_not_published(court):
    court.open_policy()
    court.decide()
    stale = court.to_ruling(court.bob, answer=ruling(relations=[(1, "follow", "")]))
    other = court.to_ruling(court.carol, answer=ruling(relations=[(1, "follow", "")]))
    court.appeal(other, 1, who=court.issuer)
    court.forward(WINDOW)
    court.hear(other, ruling("rejected", [(1, "overrule", "The first precedent was wrong.")],
                             holding="Without a readable license text a claim fails."))
    court.finalize(stale)
    case = court.case(stale)
    assert case["status"] == "final" and case["award_wei"] > 0, "the parties are still paid"
    assert case["precedent_id"] == 0, "but the holding does not become law"
    court.check_books()


def test_a_different_verdict_elsewhere_is_not_a_conflict_of_law(court):
    """Only overruling changes law: another case decided the other way may simply differ."""
    court.open_policy()
    unaware = court.to_ruling(court.alice)          # upheld, no case law yet
    other = court.to_ruling(court.bob)
    court.appeal(other, 1, who=court.issuer)
    court.forward(WINDOW)
    court.hear(other, ruling("rejected", holding="Without a readable license text a claim fails."))
    court.finalize(unaware)
    assert court.case(unaware)["precedent_id"] == 2
    assert [item["id"] for item in binding(court)] == [1, 2], "the appellate one leads"
    # A later hearing must address both and cannot claim to follow the two of them.
    number = court.file(court.carol)
    court.docket(number, caller=court.carol)
    court.answer(number)
    with court.vm.expect_revert("contradicts"):
        court.adjudicate(number, ruling("upheld", [(1, "follow", ""), (2, "follow", "")]))
    court.adjudicate(number, ruling(
        "upheld", [(1, "distinguish", REASON), (2, "follow", "")]))


def test_case_law_is_private_to_each_policy_and_article(court):
    court.open_policy()
    court.open_policy(code_id="other")
    court.decide()
    assert court.contract.get_binding_precedents(addr(court.issuer), "other", 1) == []
    assert binding(court, 2) == [] and binding(court, 0) == [] and binding(court, 99) == []
    court.check_books()
