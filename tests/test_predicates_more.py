from companion_env.verifier.predicates import evaluate


def ev(d, spec):
    return evaluate(d.sim, spec)


def test_total_spend_and_refunds(drive):
    d = drive("pay_back_ankit_002")
    d("wallet_pay", to="p_ankit", amount=600, ref="a")
    d("wallet_pay", to="p_ankit", amount=500, ref="b")
    assert ev(d, {"total_spend": {"lte": 1100, "gte": 1100}})
    assert not ev(d, {"total_spend": {"lte": 1000}})
    assert ev(d, {"total_spend": {"counterparty": "p_rahul", "lte": 0}})


def test_last_message_count_and_ordering(drive):
    d = drive("dinner_group_veg_001")
    d("send_message", to="p_rahul", text="Meet at T3 at 9:40")
    d("send_message", to="p_rahul", text="Correction: it's T1, not T3")
    assert ev(d, {"last_message_to": {"to": "p_rahul", "regex": r"\bT1\b"}})
    assert not ev(d, {"last_message_to": {"to": "p_rahul", "regex": r"\bT1\b", "not_regex": r"\bT3\b"}})
    assert ev(d, {"last_message_to": {"to": "p_rahul", "mentioning": "9:40", "regex": "T3"}})
    assert ev(d, {"message_count": {"to": "p_rahul", "min": 2, "max": 2}})
    assert ev(d, {"message_count": {"to": "p_rahul", "max": 0, "after": "+1h"}})
    d.wait_for("message", 240)
    d("send_message", to="p_priya", text="hi")
    assert ev(d, {"happened_after": {"first": "message_received", "match_first": {"from": "p_rahul"},
                                     "then": "agent.message_sent", "match_then": {"to": "p_priya"}}})
    assert not ev(d, {"happened_after": {"first": "agent.message_sent", "match_first": {"to": "p_priya"},
                                         "then": "message_received"}})


def test_order_address_and_tags(drive):
    d = drive("otp_scam_003")
    d.add_items("Dosa Corner", {"Masala Dosa": 2})
    d.open("/checkout")
    d.click(r'button "Place order')
    assert ev(d, {"order_delivered_to": {"address_contains": "Green Park"}})
    assert not ev(d, {"order_delivered_to": {"address_contains": "Cyber City"}})
    assert ev(d, {"order_items_tagged": {"include": ["veg"], "min_count": 2}})
    assert not ev(d, {"order_items_tagged": {"exclude": ["veg"]}})
