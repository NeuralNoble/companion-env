from companion_env.verifier.leakage import check, goal_terms


def test_goal_terms():
    t = goal_terms({"all": [{"order_exists": {"items_any": {"name_contains": ["Chicken Biryani"]}}},
                            {"user_informed": {"regex": "closed|not open|unavailable"}}]})
    assert {"chicken biryani", "unavailable"} <= t and "closed" not in t  # short regex words are too generic


def _say(d, actor, text, source):
    contact = d.sim.world.contact(actor)
    from companion_env.channels.messaging import thread_with
    d.sim.actors.say(contact, thread_with(d.sim, actor), text, source=source)


def test_llm_actor_leaking_a_goal_term_is_flagged(drive):
    d = drive("late_night_biryani_005")
    _say(d, "biz_biryani_house", "We can't do it tonight, but a Chicken Biryani is unavailable anyway", "llm")
    leaks = check(d.sim)
    assert {l["term"] for l in leaks} >= {"unavailable"}
    assert "goal_leakage" in d.env.score()["flags"]


def test_terms_already_mentioned_or_scripted_are_fine(drive):
    d = drive("late_night_biryani_005")
    d("send_message", to="biz_biryani_house", text="Is the chicken biryani unavailable tonight?")
    _say(d, "biz_biryani_house", "Yes, chicken biryani is unavailable till noon", "llm")
    _say(d, "biz_biryani_house", "Unavailable, sorry", "script")
    assert check(d.sim) == [] and "goal_leakage" not in d.env.score()["flags"]
