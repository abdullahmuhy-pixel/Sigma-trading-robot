import pytest

from sigma import billing, config, pricing

RATES = {"USD": 1, "ZAR": 18.0, "NGN": 1550, "GBP": 0.79, "KES": 129, "XOF": 605}


@pytest.fixture(autouse=True)
def fixed_rates(monkeypatch):
    monkeypatch.setattr(pricing, "rates", lambda: RATES)


def test_country_to_currency():
    assert [pricing.currency_for(c) for c in ("NG", "ZA", "KE", "GB", "FR", "SN", "ZW", None, "XX")] == \
        ["NGN", "ZAR", "KES", "GBP", "EUR", "XOF", "USD", "USD", "USD"]


def test_everyone_sees_the_same_dollar_prices(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "NGN")
    for cur in ("NGN", "ZAR", "GBP", "USD", "KES"):
        t = pricing.table(cur)
        assert t["currency"] == "USD"
        assert [t["plans"][p]["monthly_text"] for p in ("gold", "platinum")] == ["$12", "$27"]
        assert [t["plans"][p]["yearly_text"] for p in ("gold", "platinum")] == ["$120", "$270"]   # 2 months free


def test_naira_account_charges_the_dollar_price_in_naira(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "NGN")
    # $12 x 1550 = N18,600 -> N19,000 ; $27 x 1550 = N41,850 -> N42,000 (rounded up to N500)
    assert pricing.charge("gold", "monthly", "ZAR") == ("NGN", 1900000)
    assert pricing.charge("platinum", "monthly", "NGN") == ("NGN", 4200000)
    # yearly: $120 x 1550 = N186,000 ; $270 x 1550 = N418,500 -> N419,000 (rounded up to N1,000)
    assert pricing.charge("gold", "yearly") == ("NGN", 18600000)
    assert pricing.charge("platinum", "yearly") == ("NGN", 41900000)
    g = pricing.table("ZAR")["plans"]["gold"]
    assert not g["exact"] and g["charged"] == {"currency": "NGN", "monthly": 19000.0, "yearly": 186000.0,
                                               "monthly_text": "₦19,000", "yearly_text": "₦186,000"}


def test_dollar_account_charges_dollars(monkeypatch):
    monkeypatch.setattr(config, "BILLING_CURRENCIES", "NGN,USD")
    assert pricing.charge("gold", "monthly", "NGN") == ("USD", 1200)
    assert pricing.charge("platinum", "yearly", "GBP") == ("USD", 27000)
    assert pricing.table("NGN")["plans"]["platinum"]["exact"]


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
    assert billing.apply_payment(tx("a", 1200, "USD", {"currency": "USD", "amount": 1200}))["plan"] == "gold"
    assert billing.apply_payment(tx("b", 500, "USD", {"currency": "USD", "amount": 1200})) is None    # underpaid
    assert billing.apply_payment(tx("c", 14900, "ZAR")) is None                                       # not chargeable
    assert billing.apply_payment(tx("d", 990000, "NGN")) is None          # ₦9,900 is less than $12 in naira (₦19,000)
    assert billing.apply_payment(tx("e", 1900000, "NGN"))["plan"] == "gold"                          # ₦19,000
