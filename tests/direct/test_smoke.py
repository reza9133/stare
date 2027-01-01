from tests.direct.support import MAX_AWARD, REVIEW, TRIAL, WINDOW, addr, ruling


def test_full_life_of_a_claim(court):
    court.open_policy()
    assert court.code()["status"] == "active"
    number = court.file()
    court.docket(number, 1)
    court.answer(number)
    court.adjudicate(number)
    assert court.case(number)["status"] == "ruled"
    assert court.case(number)["trial"]["award_wei"] == MAX_AWARD
    court.forward(WINDOW)
    court.finalize(number)
    case = court.case(number)
    assert case["status"] == "final"
    assert case["precedent_id"] == 1
    assert court.withdraw(court.alice) > MAX_AWARD
    court.check_books()


def test_second_case_must_address_the_first_and_an_appeal_can_overrule(court):
    court.open_policy()
    court.decide()
    second = court.to_ruling(court.bob, answer=ruling(
        "rejected", [(1, "distinguish", "This license file is not permissive at all.")],
        holding="A file that grants no permissive license does not qualify."))
    court.appeal(second, 1, who=court.bob)
    court.reply(second)
    court.hear(second, ruling(
        "upheld", [(1, "follow", "")], holding="A permissive license file qualifies in full."))
    case = court.case(second)
    assert case["status"] == "final"
    assert case["appeal_result"] == "won"
    assert court.contract.get_precedent(1)["follows"] == 1
    assert [item["id"] for item in court.contract.get_binding_precedents(
        addr(court.issuer), "oss-fund", 1)] == [2, 1]
    court.check_books()
