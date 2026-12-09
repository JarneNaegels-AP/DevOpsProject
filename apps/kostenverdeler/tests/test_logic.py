import pytest

from logic import compute_balances, parse_amount, split_amount, suggest_settlements


def test_parse_amount_accepts_comma_and_dot():
    assert parse_amount("12,50") == 1250
    assert parse_amount("12.5") == 1250
    assert parse_amount(" 3 ") == 300


@pytest.mark.parametrize("bad", ["abc", "", "-5", "0", "NaN", "Infinity", "99999999"])
def test_parse_amount_rejects_invalid(bad):
    with pytest.raises(ValueError):
        parse_amount(bad)


def test_split_amount_distributes_every_cent():
    shares = split_amount(1000, ["c", "a", "b"])
    assert sum(shares.values()) == 1000
    assert shares == {"a": 334, "b": 333, "c": 333}


def test_split_amount_ignores_duplicates():
    assert split_amount(100, ["a", "a", "b"]) == {"a": 50, "b": 50}


def test_balances_and_settlements_net_to_zero():
    members = ["anna", "bram", "chloe"]
    expenses = [{"paid_by": "anna", "amount_cents": 3000}]
    shares = [{"member": m, "share_cents": 1000} for m in members]
    balances = compute_balances(members, expenses, shares, [])
    assert balances == {"anna": 2000, "bram": -1000, "chloe": -1000}
    assert sum(balances.values()) == 0

    suggestions = suggest_settlements(balances)
    assert sorted(suggestions) == [("bram", "anna", 1000), ("chloe", "anna", 1000)]


def test_payment_settles_debt():
    members = ["anna", "bram"]
    expenses = [{"paid_by": "anna", "amount_cents": 1000}]
    shares = [{"member": m, "share_cents": 500} for m in members]
    payments = [{"from_user": "bram", "to_user": "anna", "amount_cents": 500}]
    balances = compute_balances(members, expenses, shares, payments)
    assert balances == {"anna": 0, "bram": 0}
    assert suggest_settlements(balances) == []
