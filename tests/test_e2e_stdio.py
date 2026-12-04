"""End to end: start the real `mirakl-seller-mcp` process over stdio, talk to it with a real MCP
client, against two fake Mirakl marketplaces on localhost. Checks the raw-key auth header, the
cross-marketplace overview, and that buyer personal data never reaches the client."""
import asyncio
import json
import os
import subprocess
import sys
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client

SEEN = []


def _orders(prefix, n):
    return {"total_count": n, "orders": [
        {"order_id": f"{prefix}-{i}", "order_state": "SHIPPED" if i % 2 else "SHIPPING",
         "total_price": 10.0, "currency_iso_code": "EUR",
         "customer": {"firstname": "Marie", "lastname": "Dupont",
                      "shipping_address": {"street_1": "2 rue B", "zip_code": "69001", "city": "Lyon",
                                           "phone": "0600000000", "country_iso_code": "FRA"}},
         "customer_notification_email": "marie@example.fr"} for i in range(n)]}


class FakeMirakl(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def _send(self, code, body):
        raw = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self):
        mp, _, rest = self.path.lstrip("/").partition("/")
        SEEN.append((mp, "/" + rest, self.headers.get("Authorization", "")))
        if self.headers.get("Authorization") != f"key-{mp}":
            return self._send(401, {})
        if rest.startswith("api/account"):
            return self._send(200, {"shop_id": 11, "shop_name": f"Shop {mp}", "shop_state": "OPEN"})
        if rest.startswith("api/orders"):
            return self._send(200, _orders(mp, 3 if mp == "deca" else 2))
        self._send(404, {})

    def do_POST(self):  # never expected
        SEEN.append(("POST", self.path, ""))
        self._send(405, {})


def _serve():
    srv = HTTPServer(("127.0.0.1", 0), FakeMirakl)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    return srv


def _env(port):
    base = {k: v for k, v in os.environ.items() if not k.startswith("MIRAKL_")}
    return {**base, "MIRAKL_MARKETPLACES": "deca,lm",
            "MIRAKL_DECA_URL": f"http://127.0.0.1:{port}/deca", "MIRAKL_DECA_API_KEY": "key-deca",
            "MIRAKL_LM_URL": f"http://127.0.0.1:{port}/lm", "MIRAKL_LM_API_KEY": "key-lm"}


def test_stdio_server_against_two_fake_marketplaces():
    SEEN.clear()
    srv = _serve()
    params = StdioServerParameters(command=sys.executable, args=["-m", "mirakl_mcp.server"],
                                   env=_env(srv.server_port))

    async def run():
        async with stdio_client(params) as (r, w):
            async with ClientSession(r, w) as s:
                await s.initialize()
                tools = {t.name for t in (await s.list_tools()).tools}
                one = await s.call_tool("list_orders", {"marketplace": "deca"})
                ov = await s.call_tool("orders_overview", {"start_date": "2026-11-01T00:00:00Z"})
                return tools, one, ov

    tools, one, ov = asyncio.run(run())
    srv.shutdown()
    assert len(tools) == 13

    def text(res):
        return json.dumps([c.model_dump() for c in res.content])

    t = text(one)
    assert "deca-0" in t and "Lyon" in t
    for pii in ("Dupont", "Marie", "marie@example.fr", "2 rue B", "69001", "0600000000"):
        assert pii not in t, pii
    o = text(ov)
    assert '\\"deca\\"' in o and '\\"lm\\"' in o and "SHIPPED" in o
    assert all(x[0] != "POST" for x in SEEN)
    assert {x[2] for x in SEEN} == {"key-deca", "key-lm"}


def test_check_command():
    srv = _serve()
    out = subprocess.run([sys.executable, "-m", "mirakl_mcp.server", "--check"],
                         env=_env(srv.server_port), capture_output=True, text=True, timeout=30)
    srv.shutdown()
    assert out.returncode == 0, out.stdout + out.stderr
    assert "OK: deca" in out.stdout and "OK: lm" in out.stdout


def test_check_without_config_fails_cleanly():
    env = {k: v for k, v in os.environ.items() if not k.startswith("MIRAKL_")}
    out = subprocess.run([sys.executable, "-m", "mirakl_mcp.server", "--check"], env=env,
                         capture_output=True, text=True, timeout=30)
    assert out.returncode == 1 and "MIRAKL_URL" in out.stdout
