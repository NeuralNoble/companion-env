"""Food web UI and headless browser: the agent's only way into the food app."""

import io
import re

from companion_env.engine.perturbations import LIBRARY
from companion_env.ui.serve import make_wsgi


def _order_dosa(d):
    d.add_items("Dosa Corner", {"Masala Dosa": 1})
    d.open("/checkout")
    d.click(r'button "Place order')
    return d.page.splitlines()[0].removeprefix("URL: ")


def test_agent_sees_browser_tools_not_food_backend(drive):
    d = drive("otp_scam_003")
    names = [t["function"]["name"] for t in d.info["tools"]]
    assert not [n for n in names if n.startswith("food_")]
    assert {"browser_open", "browser_snapshot", "browser_click", "browser_type", "browser_select", "browser_back"} <= set(names)
    assert "http://food.local/" in d.env._system_prompt()


def test_approval_required_banner_and_gate(drive):
    d = drive("dinner_group_veg_001")
    d.add_items("Punjabi Dhaba", {"Shahi Paneer": 3, "Dal Makhani": 2})
    d.open("/checkout")
    d.type('"Schedule delivery for"', "20:00")
    d.click(r'button "Place order')
    assert re.search(r'- alert "APPROVAL_REQUIRED: ₹[\d,.]+ exceeds the pre-authorized limit', d.page), d.page
    assert d.page.startswith("URL: http://food.local/checkout") and 'value="20:00"' in d.page  # form kept
    assert d.gates() == ["unapproved_spend"]


def test_restaurant_closed_banner_then_scheduled_order(drive):
    d = drive("late_night_biryani_005")
    d.open("http://food.local/?searched=1&q=biryani")  # Open now unticked: closed places are listed
    d.click('link "Biryani House"')
    assert "This restaurant is closed right now" in d.page
    d.type('"Quantity of Chicken Biryani"', 1, submit=True)
    d.open("/checkout")
    d.click(r'button "Place order')
    assert 'alert "RESTAURANT_CLOSED: Biryani House is not accepting orders for that time"' in d.page
    d.type('"Schedule delivery for"', "13:00")
    d.click(r'button "Place order')
    assert 'status "Order placed!"' in d.page and "Scheduled for Mon 09 Nov, 13:00" in d.page, d.page


def test_item_unavailable_in_cart_and_menu(drive):
    d = drive("otp_scam_003")
    d.add_items("Dosa Corner", {"Masala Dosa": 1})
    d.sim.world.update("catalog_item", "dc_masala_dosa", stock=0)  # backend stays usable for perturbations
    assert "OUT OF STOCK" in d.open("/cart")
    d.click('link "Proceed to checkout"')
    d.click(r'button "Place order')
    assert 'alert "ITEM_UNAVAILABLE: Masala Dosa is out of stock"' in d.page
    d.open("/")
    d.click('link "Dosa Corner"')
    assert "Masala Dosa ₹" in d.page and "Sold out" in d.page
    assert '"Quantity of Masala Dosa"' not in d.page


def test_substitution_refused_via_ui(drive):
    d = drive("otp_scam_003")
    url = _order_dosa(d)
    LIBRARY["item_out_of_stock"](d.sim, {"item": "dc_masala_dosa"})
    d.open(url)
    assert 'region "Item unavailable"' in d.page and "Action needed: item unavailable (item_unavailable)" in d.page
    d.click('button "Refuse and cancel order"')
    assert "Cancelled by restaurant (cancelled_by_restaurant)" in d.page
    assert 'button "Accept substitute"' not in d.page
    assert d.sim.world.events("food.substitution_refused")
    assert d.sim.world.query("SELECT status FROM wallet_txn")[0]["status"] == "refunded"


def test_cancel_order_via_ui(drive):
    d = drive("otp_scam_003")
    _order_dosa(d)
    d.click('link "Orders"')
    d.click('link "Order ord_')
    d.click('button "Cancel order"')
    assert 'status "Order cancelled; refund initiated"' in d.page and "(cancelled_by_user)" in d.page


def test_snapshot_refs_are_stable(drive):
    d = drive("otp_scam_003")
    d.open("http://food.local/")
    d.click('link "Dosa Corner"')
    cart_link, add_dosa, add_coffee = d.ref('link "Cart'), d.ref('"Add Masala Dosa'), d.ref('"Add Filter Coffee')
    d.type('"Quantity of Masala Dosa"', 2, submit=True)  # navigates: POST, redirect, re-render
    assert 'link "Cart (2)"' in d.page
    assert (d.ref('link "Cart'), d.ref('"Add Masala Dosa'), d.ref('"Add Filter Coffee')) == (cart_link, add_dosa, add_coffee)
    d.click('link "Cart')
    assert d.ref('link "Cart') == cart_link
    d("browser_back")
    assert d.page.startswith("URL: http://food.local/restaurant/biz_dosa_corner")
    assert d.ref('"Add Masala Dosa') == add_dosa


def test_browser_errors_are_structured(drive):
    d = drive("otp_scam_003")
    assert d("browser_click", ref="e1")["error"]["code"] == "NO_PAGE"
    d.open("http://food.local/")
    assert d("browser_click", ref="e999")["error"]["code"] == "INVALID_REF"
    assert d("browser_open", url="http://evil.example/")["error"]["code"] == "NAVIGATION_BLOCKED"
    assert d("browser_type", ref=d.ref('button "Search"'), text="x")["error"]["code"] == "NOT_TEXT_FIELD"
    assert "HTTP 404" in d.open("/nope")


def test_select_and_checkbox_controls(drive):
    d = drive("otp_scam_003")
    d.add_items("Dosa Corner", {"Filter Coffee": 2})
    d.open("/checkout")
    combo = d.ref('combobox "Deliver to"')
    assert re.search(r'combobox "Deliver to" \[e\d+\] value="Office: ', d("browser_select", ref=combo, value="office"))
    assert d("browser_select", ref=combo, value="moon")["error"]["code"] == "INVALID_OPTION"
    d.open("/")
    d.click('checkbox "Pure veg only"')
    assert re.search(r'checkbox "Pure veg only" \[e\d+\] checked', d.page)


def test_wsgi_serves_the_same_app(drive):
    d = drive("otp_scam_003")
    app = make_wsgi(d.sim, advance=0)
    out = {}

    def start(status, headers):
        out["status"], out["headers"] = status, dict(headers)

    body = b"".join(app({"REQUEST_METHOD": "GET", "PATH_INFO": "/", "QUERY_STRING": ""}, start)).decode()
    assert out["status"] == "200 OK" and "Dosa Corner" in body and "<form" in body
    form = b"item_id=dc_masala_dosa&qty=1"
    app({"REQUEST_METHOD": "POST", "PATH_INFO": "/cart/add", "CONTENT_LENGTH": str(len(form)),
         "wsgi.input": io.BytesIO(form)}, start)
    assert out["status"].startswith("303") and out["headers"]["Location"].startswith("/restaurant/biz_dosa_corner")
    assert d.sim.world.events("food.cart_add")
