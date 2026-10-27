"""Opt-in context saving: only the newest page snapshots reach the policy in full."""

from companion_env.context import ELIDED, elide_pages


def page(url, body):
    return {"role": "tool", "tool_call_id": url, "content": f"URL: {url}\nTitle: {url} page\n{body}"}


MESSAGES = [
    {"role": "system", "content": "rules"},
    page("http://food.local/", "- button \"Add\" [e1]"),
    {"role": "tool", "tool_call_id": "w", "content": '{"waited_minutes": 5}'},
    page("http://food.local/cart", "- button \"Pay\" [e9]"),
    {"role": "user", "content": "<events>...</events>"},
    page("http://food.local/order", "- text \"Delivered\""),
]


def test_keeps_the_newest_pages_and_the_head_of_older_ones():
    seen = elide_pages(MESSAGES, keep=1)
    assert seen[5] == MESSAGES[5]
    assert seen[1]["content"] == f"URL: http://food.local/\nTitle: http://food.local/ page\n{ELIDED}"
    assert "[e9]" not in seen[3]["content"] and seen[3]["content"].startswith("URL: http://food.local/cart")
    assert seen[2] == MESSAGES[2] and seen[4] == MESSAGES[4]  # non-page messages untouched
    assert "[e1]" in MESSAGES[1]["content"]  # the input (the trajectory) is not modified


def test_keep_two_and_nothing_to_elide():
    seen = elide_pages(MESSAGES, keep=2)
    assert ELIDED in seen[1]["content"] and seen[3] == MESSAGES[3] and seen[5] == MESSAGES[5]
    assert elide_pages(MESSAGES, keep=3) is MESSAGES
    one_page = MESSAGES[:3]
    assert elide_pages(one_page, keep=1) is one_page
