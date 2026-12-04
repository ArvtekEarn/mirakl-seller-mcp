"""MCP tools. All read-only: nothing here can accept, ship, refund, reprice or change stock."""
from __future__ import annotations

from collections import Counter
from typing import Literal

try:  # mcp >= 2
    from mcp.server.mcpserver import MCPServer as _Server
except ImportError:  # mcp 1.x
    from mcp.server.fastmcp import FastMCP as _Server

from .client import MiraklClient, MiraklError

mcp = _Server(
    "mirakl-seller",
    instructions=(
        "Read-only access to the user's own seller shop(s) on Mirakl-powered marketplaces "
        "(e.g. Decathlon, Carrefour, Leroy Merlin, Fnac Darty, Conforama). Tools: shop info, "
        "orders, offers, competing offers per product, returns, customer message threads, "
        "invoices and payout cycles, and an overview across all configured marketplaces. "
        "When several marketplaces are configured, pass marketplace= (see list_marketplaces). "
        "Buyer names, addresses, e-mails and phone numbers are removed before results reach you."
    ),
)

_client: MiraklClient | None = None


def client() -> MiraklClient:
    global _client
    if _client is None:
        _client = MiraklClient()
    return _client


OrderState = Literal["STAGING", "WAITING_ACCEPTANCE", "WAITING_DEBIT", "WAITING_DEBIT_PAYMENT",
                     "SHIPPING", "SHIPPED", "TO_COLLECT", "RECEIVED", "CLOSED", "REFUSED",
                     "CANCELED"]


@mcp.tool()
def list_marketplaces() -> list[dict]:
    """The marketplaces configured on this machine (names to pass as marketplace=)."""
    return [{"marketplace": m.name, "url": m.url, "shop_id": m.shop_id}
            for m in client().marketplaces.values()]


@mcp.tool()
def shop_info(marketplace: str | None = None) -> dict:
    """The seller's shop on this marketplace: state, grade, evaluations count, currency, channels (A01)."""
    return client().get("/api/account", marketplace=marketplace)


@mcp.tool()
def list_orders(marketplace: str | None = None, order_states: list[OrderState] | None = None,
                start_date: str | None = None, end_date: str | None = None,
                start_update_date: str | None = None, has_incident: bool | None = None,
                max: int = 50, offset: int = 0) -> dict:
    """List orders, newest first (OR11). Dates ISO 8601, e.g. 2026-12-01T00:00:00Z. max <= 100.
    Response has total_count; page with offset."""
    return client().get("/api/orders", {
        "order_state_codes": order_states, "start_date": start_date, "end_date": end_date,
        "start_update_date": start_update_date, "has_incident": has_incident,
        "max": min(max, 100), "offset": offset, "sort": "dateCreated", "order": "desc"},
        marketplace=marketplace)


@mcp.tool()
def get_orders(order_ids: list[str], marketplace: str | None = None) -> dict:
    """Specific orders by id, with lines, prices, commission and shipping city/country (OR11)."""
    return client().get("/api/orders", {"order_ids": order_ids, "max": 100}, marketplace=marketplace)


@mcp.tool()
def list_offers(marketplace: str | None = None, sku: str | None = None,
                product_id: str | None = None, max: int = 50, offset: int = 0) -> dict:
    """The seller's offers: price, quantity, state, discount, product (OF21). max <= 100."""
    return client().get("/api/offers", {"sku": sku, "product_id": product_id,
                                        "max": min(max, 100), "offset": offset},
                        marketplace=marketplace)


@mcp.tool()
def get_offer(offer_id: str, marketplace: str | None = None) -> dict:
    """One offer in detail (OF22)."""
    return client().get(f"/api/offers/{offer_id}", marketplace=marketplace)


@mcp.tool()
def competing_offers(product_ids: list[str], marketplace: str | None = None,
                     all_offers: bool = True) -> dict:
    """All active offers on given products (yours and competitors'), to compare prices (P11).
    product_ids: EANs or the marketplace's product SKUs, up to 100."""
    return client().get("/api/products/offers", {"product_ids": product_ids[:100],
                                                 "all_offers": all_offers},
                        marketplace=marketplace)


@mcp.tool()
def list_returns(marketplace: str | None = None, return_state: str | None = None,
                 created_from: str | None = None, created_to: str | None = None,
                 order_commercial_id: str | None = None, limit: int = 50,
                 page_token: str | None = None) -> dict:
    """Returns with reasons and states, newest first (RT11). limit <= 100.
    Page with next_page_token from the response."""
    return client().get("/api/returns", {
        "return_state": return_state, "return_creation_date_from": created_from,
        "return_creation_date_to": created_to, "order_commercial_id": order_commercial_id,
        "sort": "date_created,DESC", "limit": min(limit, 100), "page_token": page_token},
        marketplace=marketplace)


@mcp.tool()
def list_message_threads(marketplace: str | None = None, updated_since: str | None = None,
                         entity_type: str | None = None, entity_id: str | None = None,
                         with_messages: bool = False, limit: int = 20,
                         page_token: str | None = None) -> dict:
    """Customer and operator message threads (M11), e.g. to find unanswered questions.
    entity_type MMP_ORDER + entity_id = an order id narrows to one order."""
    return client().get("/api/inbox/threads", {
        "updated_since": updated_since, "entity_type": entity_type, "entity_id": entity_id,
        "with_messages": with_messages, "limit": min(limit, 100),
        "page_token": page_token},
        marketplace=marketplace)


@mcp.tool()
def get_message_thread(thread_id: str, marketplace: str | None = None) -> dict:
    """One message thread with its messages (M10). Message text is shown as written."""
    return client().get(f"/api/inbox/threads/{thread_id}", marketplace=marketplace)


@mcp.tool()
def list_accounting_documents(marketplace: str | None = None, start_date: str | None = None,
                              end_date: str | None = None, payment_status: str | None = None,
                              max: int = 50, offset: int = 0) -> dict:
    """Invoices and credit notes from the operator, newest first: commission, fees, payouts (IV01).
    If the marketplace uses Enhanced Seller Invoicing, use list_billing_cycles instead."""
    return client().get("/api/invoices", {"start_date": start_date, "end_date": end_date,
                                          "payment_status": payment_status,
                                          "sort": "dateCreated", "order": "desc",
                                          "max": min(max, 100), "offset": offset},
                        marketplace=marketplace)


@mcp.tool()
def list_billing_cycles(marketplace: str | None = None, start_date: str | None = None,
                        end_date: str | None = None, limit: int = 20,
                        page_token: str | None = None) -> dict:
    """Seller billing cycles and payout states, newest first (SBC11). limit <= 100.
    Page with next_page_token from the response."""
    return client().get("/api/seller-billing-cycles", {
        "start_date": start_date, "end_date": end_date, "sort": "dateCreated,DESC",
        "limit": min(limit, 100), "page_token": page_token}, marketplace=marketplace)


@mcp.tool()
def orders_overview(start_date: str, end_date: str | None = None,
                    max_orders_per_marketplace: int = 1000) -> dict:
    """Across ALL configured marketplaces: order count and value per state since start_date
    (ISO 8601). Reads up to max_orders_per_marketplace orders each (100 per call)."""
    out: dict = {}
    for name in client().marketplaces:
        states: Counter = Counter()
        value: Counter = Counter()
        seen, total, offset = 0, None, 0
        try:
            while seen < max_orders_per_marketplace:
                page = client().get("/api/orders", {"start_date": start_date, "end_date": end_date,
                                                    "max": 100, "offset": offset},
                                    marketplace=name)
                orders = page.get("orders", [])
                total = page.get("total_count", total)
                for o in orders:
                    st = o.get("order_state", "?")
                    states[st] += 1
                    value[f"{st} {o.get('currency_iso_code', '')}".strip()] += float(o.get("total_price") or 0)
                seen += len(orders)
                offset += len(orders)
                if len(orders) < 100:
                    break
        except MiraklError as e:
            out[name] = {"error": str(e)}
            continue
        out[name] = {"orders_read": seen, "total_count": total, "by_state": dict(states),
                     "value_by_state": {k: round(v, 2) for k, v in value.items()},
                     "complete": total is None or seen >= total}
    return out


def check() -> int:
    """`mirakl-seller-mcp --check`: read the shop info on each marketplace, without the AI."""
    try:
        names = list(client().marketplaces)
        if not names:
            client().pick(None)  # raises the "how to configure" message
    except MiraklError as e:
        print(f"FAILED: {e}")
        return 1
    bad = 0
    for n in names:
        try:
            acc = client().get("/api/account", marketplace=n)
            print(f"OK: {n}: shop {acc.get('shop_id', '?')} '{acc.get('shop_name', '?')}', "
                  f"state {acc.get('shop_state', '?')}.")
        except MiraklError as e:
            print(f"FAILED: {e}")
            bad += 1
    return 1 if bad else 0


def main() -> None:
    import sys
    if "--check" in sys.argv[1:]:
        raise SystemExit(check())
    if "--version" in sys.argv[1:]:
        from . import __version__
        print(__version__)
        return
    mcp.run()


if __name__ == "__main__":
    main()
