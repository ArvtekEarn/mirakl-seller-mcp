"""Every tool calls a real GET operation of Mirakl's published seller API, with query names the
spec lists (plus Mirakl's generic pagination/sort names), and never anything but GET."""
import asyncio
import json
import re
from pathlib import Path

import httpx
import respx

from mirakl_mcp import server
from mirakl_mcp.client import Marketplace, MiraklClient

SPEC = json.loads((Path(__file__).parent / "mirakl-shop-api-get-ops.json").read_text())
GENERIC = {"max", "offset", "sort", "order", "limit", "page_token", "shop_id"}
URL = "https://shop.example.mirakl.net"

CALLS = {
    "shop_info": ({}, "A01"),
    "list_orders": ({"order_states": ["SHIPPING"], "start_date": "2026-12-01T00:00:00Z"}, "OR11"),
    "get_orders": ({"order_ids": ["A-1", "A-2"]}, "OR11"),
    "list_offers": ({"sku": "S1"}, "OF21"),
    "get_offer": ({"offer_id": "2001"}, "OF22"),
    "competing_offers": ({"product_ids": ["3608439000000"]}, "P11"),
    "list_returns": ({"return_state": "WAITING_RETURN"}, "RT11"),
    "list_message_threads": ({"updated_since": "2026-12-01T00:00:00Z"}, "M11"),
    "get_message_thread": ({"thread_id": "t-1"}, "M10"),
    "list_accounting_documents": ({"start_date": "2026-11-01T00:00:00Z"}, "IV01"),
    "list_billing_cycles": ({}, "SBC11"),
}


def _matches(template, path):
    return re.fullmatch(re.sub(r"\{[^}]+\}", "[^/]+", template), path) is not None


def test_every_tool_hits_a_spec_get_with_known_params():
    server._client = MiraklClient({"m": Marketplace("m", URL, "key-1")}, keep_pii=False)
    with respx.mock(assert_all_called=False) as mock:
        route = mock.get(url__startswith=URL).mock(return_value=httpx.Response(200, json={}))
        for tool, (args, op) in CALLS.items():
            route.calls.reset()
            asyncio.run(server.mcp.call_tool(tool, args))
            req = route.calls.last.request
            assert req.method == "GET"
            assert _matches(SPEC[op]["path"], req.url.path), (tool, req.url.path)
            unknown = set(req.url.params) - set(SPEC[op]["query"]) - GENERIC
            assert not unknown, (tool, unknown)
            # Mirakl's docs name each op's paging style; the other style's params would be ignored.
            sent = set(req.url.params)
            if SPEC[op]["pagination"] == "seek":
                assert not sent & {"max", "offset", "order"}, (tool, sent)
            elif SPEC[op]["pagination"] == "offset":
                assert not sent & {"limit", "page_token"}, (tool, sent)
            else:
                assert not sent & {"max", "offset", "limit", "page_token"}, (tool, sent)
            if "sort" in req.url.params and SPEC[op]["pagination"] == "seek":
                assert re.fullmatch(r"\w+,(ASC|DESC)", req.url.params["sort"]), (tool, req.url.params)
            assert req.headers["Authorization"] == "key-1"
    server._client = None


def test_tool_count_and_read_only_names():
    tools = asyncio.run(server.mcp.list_tools())
    names = {t.name for t in tools}
    assert len(names) == 13
    assert not any(w in n for n in names for w in ("update", "accept", "ship", "refund", "delete", "create"))
