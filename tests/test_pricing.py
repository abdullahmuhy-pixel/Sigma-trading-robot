import pytest

from sigma import billing, config, pricing

RATES = {"USD": 1, "ZAR": 18.0, "NGN": 1550, "GBP": 0.79, "KES": 129, "XOF": 605}


@pytest.fixture(autouse=True)
def fixed_rates(monkeypatch):
    monkeypatch.setattr(pricing, "rates", lambda: RATES)


def test_country_to_currency():
    assert [pricing.currency_for(c) for c in ("NG", "ZA", "KE", "GB", "FR", "SN", "ZW", None, "XX")] == \
        ["NGN", "ZAR", "KES", "GBP", "EUR", "XOF", "USD", "USD", "USD"]


def test_south_african_account_charges_rand_and_shows_it(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "ZAR")
    assert pricing.charge("gold", "monthly", "ZAR") == ("ZAR", 14900)
    assert pricing.charge("platinum", "yearly", "NGN") == ("ZAR", 440000)       # $24 x 18 = R432 -> R440, x10
    za, ng = pricing.table("ZAR")["plans"]["gold"], pricing.table("NGN")["plans"]["gold"]
    assert za["monthly_text"] == "R149" and za["exact"]
    assert ng["monthly_text"] == "R165 ≈ ₦14,208" and not ng["exact"]          # $9 x 18 = R162 -> R165
    assert ng["charged"] == {"currency": "ZAR", "monthly": 165.0, "yearly": 1650.0,
                             "monthly_text": "R165", "yearly_text": "R1,650"}
    assert pricing.table("GBP")["plans"]["gold"]["monthly_text"] == "R165 ≈ £7.24"


def test_nigerian_account_charges_naira_or_dollars(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "NGN,USD")
    assert pricing.charge("gold", "monthly", "NGN") == ("NGN", 990000)            # ₦9,900 in kobo
    assert pricing.charge("gold", "monthly", "ZAR") == ("USD", 900)               # $9
    assert pricing.charge("platinum", "yearly", "GBP") == ("USD", 24000)          # $240
    assert pricing.table("NGN")["plans"]["gold"]["monthly_text"] == "₦9,900"
    assert pricing.table("USD")["plans"]["platinum"]["monthly_text"] == "$24"
    assert pricing.table("ZAR")["plans"]["gold"]["monthly_text"] == "$9 ≈ R162"
    assert pricing.table("KES")["plans"]["gold"]["yearly_text"] == "$90 ≈ KSh 11,610"


def test_naira_only_account(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "NGN")
    assert pricing.charge("gold", "monthly", "NGN") == ("NGN", 990000)            # Nigerians: ₦9,900
    assert pricing.charge("gold", "monthly", "GBP") == ("NGN", 1400000)           # $9 x 1550 = ₦13,950 -> ₦14,000
    assert pricing.charge("platinum", "monthly", "USD") == ("NGN", 3750000)       # $24 x 1550 = ₦37,200 -> ₦37,500
    assert pricing.table("USD")["plans"]["gold"]["monthly_text"] == "₦14,000 ≈ $9.03"
    assert pricing.table("NGN")["plans"]["platinum"]["yearly_text"] == "₦249,000"


def test_unsupported_charge_currency_is_converted_and_rounded(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "KES")
    assert pricing.charge("gold", "monthly", "KES") == ("KES", 120000)             # fixed KSh 1,200
    assert pricing.charge("gold", "monthly", "GBP") == ("KES", 120000)             # $9 x 129 = 1,161 -> KSh 1,200
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "XOF")
    cur, amt = pricing.charge("gold", "monthly", "XOF")
    assert cur == "XOF" and amt == 545000                                          # 9 x 605 = 5,445 -> CFA 5,450


def test_payment_must_match_the_quoted_price(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "NGN,USD")
    monkeypatch.setattr(config, "PAYSTACK_SECRET_KEY", "sk_test")
    monkeypatch.setattr(billing, "set_profile_plan", lambda *a: None)
    import os, tempfile
    from sigma import db
    db.connect(os.path.join(tempfile.mkdtemp(), "p.db"))
    tx = lambda ref, amt, cur, meta=None: {"status": "success", "reference": ref, "amount": amt, "currency": cur,
        "metadata": {"user_id": "u", "plan": "gold", "period": "monthly", **(meta or {})},
        "customer": {"customer_code": "C1", "email": "u@x.com"}}
    assert billing.apply_payment(tx("a", 900, "USD", {"currency": "USD", "amount": 900}))["plan"] == "gold"
    assert billing.apply_payment(tx("b", 500, "USD", {"currency": "USD", "amount": 900})) is None     # underpaid
    assert billing.apply_payment(tx("c", 14900, "ZAR")) is None                                       # not chargeable
    assert billing.apply_payment(tx("d", 990000, "NGN"))["plan"] == "gold"                           # ₦9,900
