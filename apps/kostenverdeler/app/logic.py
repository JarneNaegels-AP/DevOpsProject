from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

MAX_CENTS = 100_000_000  # 1.000.000 euro


def parse_amount(text: str) -> int:
    """Zet '12,50' of '12.50' om naar centen. Gooit ValueError bij ongeldige invoer."""
    try:
        value = Decimal(text.strip().replace(",", "."))
    except InvalidOperation:
        raise ValueError("Ongeldig bedrag")
    if not value.is_finite():
        raise ValueError("Ongeldig bedrag")
    cents = int((value * 100).to_integral_value(ROUND_HALF_UP))
    if cents <= 0 or cents > MAX_CENTS:
        raise ValueError("Bedrag buiten bereik")
    return cents


def split_amount(total_cents: int, participants: list[str]) -> dict[str, int]:
    """Verdeel een bedrag in centen; de rest gaat naar de eerste deelnemers (alfabetisch)."""
    unique = sorted(set(participants))
    if total_cents <= 0 or not unique:
        raise ValueError("Ongeldige verdeling")
    base, rest = divmod(total_cents, len(unique))
    return {p: base + (1 if i < rest else 0) for i, p in enumerate(unique)}


def compute_balances(members, expenses, shares, payments) -> dict[str, int]:
    """Positief saldo = krijgt nog geld, negatief = moet nog betalen."""
    balances = {m: 0 for m in members}
    for e in expenses:
        balances[e["paid_by"]] += e["amount_cents"]
    for s in shares:
        balances[s["member"]] -= s["share_cents"]
    for p in payments:
        balances[p["from_user"]] += p["amount_cents"]
        balances[p["to_user"]] -= p["amount_cents"]
    return balances


def suggest_settlements(balances: dict[str, int]) -> list[tuple[str, str, int]]:
    """Geef (van, naar, bedrag) terug met zo weinig mogelijk betalingen."""
    debtors = sorted(([m, -b] for m, b in balances.items() if b < 0), key=lambda x: (-x[1], x[0]))
    creditors = sorted(([m, b] for m, b in balances.items() if b > 0), key=lambda x: (-x[1], x[0]))
    result = []
    i = j = 0
    while i < len(debtors) and j < len(creditors):
        amount = min(debtors[i][1], creditors[j][1])
        result.append((debtors[i][0], creditors[j][0], amount))
        debtors[i][1] -= amount
        creditors[j][1] -= amount
        if debtors[i][1] == 0:
            i += 1
        if creditors[j][1] == 0:
            j += 1
    return result
