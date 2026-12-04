import httpx
import pytest
import respx

from mirakl_mcp.client import Marketplace, MiraklClient, MiraklError, load_marketplaces, strip_pii

ORDER = {"orders": [{"order_id": "A-1", "order_state": "SHIPPING", "total_price": 59.9,
                     "currency_iso_code": "EUR", "customer_notification_email": "x@y.fr",
                     "customer": {"firstname": "Marie", "lastname": "Dupont", "customer_id": "c1",
                                  "billing_address": {"street_1": "1 rue A", "city": "Lyon"},
                                  "shipping_address": {"street_1": "2 rue B", "zip_code": "69001",
                                                       "phone": "0600000000", "city": "Lyon",
                                                       "country_iso_code": "FRA"}},
                     "order_lines": [{"offer_sku": "SKU1", "quantity": 1, "price": 59.9}]}],
         "total_count": 1}


def test_strip_pii_keeps_city_and_business_data():
    out = strip_pii(ORDER)
    o = out["orders"][0]
    assert o["customer"]["shipping_address"] == {"city": "Lyon", "country_iso_code": "FRA"}
    assert "billing_address" not in o["customer"] and "firstname" not in o["customer"]
    assert "customer_notification_email" not in o
    assert o["order_lines"][0]["offer_sku"] == "SKU1" and o["total_price"] == 59.9


def test_load_single_and_several_marketplaces():
    one = load_marketplaces({"MIRAKL_URL": "https://a.mirakl.net/", "MIRAKL_API_KEY": "k"})
    assert list(one) == ["default"] and one["default"].url == "https://a.mirakl.net"
    many = load_marketplaces({"MIRAKL_MARKETPLACES": "Decathlon, leroy-merlin",
                              "MIRAKL_DECATHLON_URL": "https://d", "MIRAKL_DECATHLON_API_KEY": "k1",
                              "MIRAKL_LEROY_MERLIN_URL": "https://l", "MIRAKL_LEROY_MERLIN_API_KEY": "k2",
                              "MIRAKL_LEROY_MERLIN_SHOP_ID": "42"})
    assert set(many) == {"decathlon", "leroy-merlin"} and many["leroy-merlin"].shop_id == "42"
    with pytest.raises(MiraklError, match="MIRAKL_CARREFOUR_URL"):
        load_marketplaces({"MIRAKL_MARKETPLACES": "carrefour"})


def test_pick_rules():
    c = MiraklClient({"a": Marketplace("a", "https://a", "k"), "b": Marketplace("b", "https://b", "k")})
    with pytest.raises(MiraklError, match="pass marketplace"):
        c.pick(None)
    assert c.pick("B").name == "b"
    with pytest.raises(MiraklError, match="Unknown marketplace"):
        c.pick("z")
    with pytest.raises(MiraklError, match="MIRAKL_URL"):
        MiraklClient({}).pick(None)


@respx.mock
def test_get_encodes_params_adds_shop_id_and_strips():
    route = respx.get("https://a/api/orders").mock(return_value=httpx.Response(200, json=ORDER))
    c = MiraklClient({"a": Marketplace("a", "https://a", "key", shop_id="7")}, keep_pii=False)
    out = c.get("/api/orders", {"order_state_codes": ["SHIPPING", "SHIPPED"], "has_incident": False,
                                "start_date": None})
    p = route.calls.last.request.url.params
    assert p["order_state_codes"] == "SHIPPING,SHIPPED" and p["has_incident"] == "false"
    assert p["shop_id"] == "7" and "start_date" not in p
    assert route.calls.last.request.headers["Authorization"] == "key"
    assert "Dupont" not in str(out)


@respx.mock
def test_keep_pii_opt_out():
    respx.get("https://a/api/orders").mock(return_value=httpx.Response(200, json=ORDER))
    c = MiraklClient({"a": Marketplace("a", "https://a", "key")}, keep_pii=True)
    assert "Dupont" in str(c.get("/api/orders"))


@respx.mock
@pytest.mark.parametrize("code,msg", [(401, "refused"), (403, "may not"), (429, "rate limit"),
                                      (500, "error 500")])
def test_errors(code, msg):
    respx.get("https://a/api/account").mock(return_value=httpx.Response(code, text="x"))
    with pytest.raises(MiraklError, match=msg):
        MiraklClient({"a": Marketplace("a", "https://a", "k")}).get("/api/account")


@respx.mock
def test_404_is_empty():
    respx.get("https://a/api/offers/9").mock(return_value=httpx.Response(404))
    assert MiraklClient({"a": Marketplace("a", "https://a", "k")}).get("/api/offers/9") == {}


def test_unreachable_url_is_a_plain_error():
    c = MiraklClient({"m": Marketplace("m", "https://nope.example.mirakl.net", "k")}, keep_pii=False)
    with respx.mock() as mock:
        mock.get(url__startswith="https://nope").mock(side_effect=httpx.ConnectError("dns"))
        with pytest.raises(MiraklError, match="cannot reach"):
            c.get("/api/account")
