"""Small Mirakl shop-API client: GET only, one or more marketplaces, buyer personal data removed.

Mirakl runs the seller side of many marketplaces (Decathlon, Carrefour, Leroy Merlin, Fnac Darty,
Conforama, ...). Each marketplace has its own instance URL; the seller creates an API key in that
marketplace's back office (My user settings > API key). The same shop API answers on all of them.
"""
from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Any

import httpx

# Personal data of buyers (and of the shop's own bank/legal records) that never leaves this
# process. City, state and country are kept so sales can still be analysed by region.
PII_KEYS = {
    "firstname", "lastname", "first_name", "last_name", "civility", "email",
    "customer_notification_email", "phone", "phone_secondary", "phone_number", "contact_phone",
    "contact_name", "street_1", "street_2", "street1", "street2", "zip_code", "additional_info",
    "company", "company_2", "company2", "billing_address", "accounting_contact",
    "delivery_contact", "organization", "customer_organization", "from_name",
    "to_customer_name", "display_name", "birth_date", "birth_city", "birth_country", "iban",
    "bic", "bank_street", "bank_zip", "VAT_number", "identification_number",
    "tax_identification_number", "tax_id_number", "electronic_address",
}


def strip_pii(obj: Any) -> Any:
    """Return a copy with personal data removed (nested dicts and lists included)."""
    if isinstance(obj, dict):
        return {k: strip_pii(v) for k, v in obj.items() if k not in PII_KEYS}
    if isinstance(obj, list):
        return [strip_pii(v) for v in obj]
    return obj


try:  # mcp >= 2 only shows the message of a ToolError to the client
    from mcp.server.mcpserver.exceptions import ToolError as _Base
except ImportError:  # mcp 1.x
    try:
        from mcp.server.fastmcp.exceptions import ToolError as _Base
    except ImportError:
        _Base = RuntimeError


class MiraklError(_Base):
    pass


@dataclass
class Marketplace:
    name: str
    url: str
    api_key: str
    shop_id: str | None = None


def _env_name(name: str) -> str:
    return re.sub(r"[^A-Z0-9]", "_", name.upper())


def load_marketplaces(env: dict[str, str] | None = None) -> dict[str, Marketplace]:
    """Read marketplaces from the environment.

    One marketplace:   MIRAKL_URL, MIRAKL_API_KEY (optional MIRAKL_SHOP_ID)
    Several:           MIRAKL_MARKETPLACES=decathlon,carrefour and, for each,
                       MIRAKL_DECATHLON_URL, MIRAKL_DECATHLON_API_KEY (optional ..._SHOP_ID)
    """
    env = dict(os.environ if env is None else env)
    out: dict[str, Marketplace] = {}
    names = [n.strip() for n in env.get("MIRAKL_MARKETPLACES", "").split(",") if n.strip()]
    for n in names:
        p = f"MIRAKL_{_env_name(n)}_"
        url, key = env.get(p + "URL", ""), env.get(p + "API_KEY", "")
        if not url or not key:
            raise MiraklError(f"Marketplace '{n}': set {p}URL and {p}API_KEY.")
        out[n.lower()] = Marketplace(n.lower(), url.rstrip("/"), key, env.get(p + "SHOP_ID") or None)
    if not out and env.get("MIRAKL_URL") and env.get("MIRAKL_API_KEY"):
        out["default"] = Marketplace("default", env["MIRAKL_URL"].rstrip("/"), env["MIRAKL_API_KEY"],
                                     env.get("MIRAKL_SHOP_ID") or None)
    return out


class MiraklClient:
    def __init__(self, marketplaces: dict[str, Marketplace] | None = None,
                 http: httpx.Client | None = None, keep_pii: bool | None = None):
        self.marketplaces = load_marketplaces() if marketplaces is None else marketplaces
        if keep_pii is None:
            keep_pii = os.environ.get("MIRAKL_KEEP_PII", "") == "1"
        self.keep_pii = keep_pii
        self.http = http or httpx.Client(timeout=30)

    def pick(self, marketplace: str | None) -> Marketplace:
        if not self.marketplaces:
            raise MiraklError("No marketplace configured. Set MIRAKL_URL and MIRAKL_API_KEY "
                              "(API key: your marketplace back office > My user settings > API key).")
        if marketplace is None:
            if len(self.marketplaces) == 1:
                return next(iter(self.marketplaces.values()))
            raise MiraklError("Several marketplaces configured; pass marketplace= one of "
                              + ", ".join(self.marketplaces))
        m = self.marketplaces.get(marketplace.lower())
        if m is None:
            raise MiraklError(f"Unknown marketplace '{marketplace}'. Configured: "
                              + ", ".join(self.marketplaces))
        return m

    def get(self, path: str, params: dict[str, Any] | None = None,
            marketplace: str | None = None) -> Any:
        m = self.pick(marketplace)
        clean: dict[str, Any] = {}
        for k, v in (params or {}).items():
            if v is None:
                continue
            if isinstance(v, bool):
                v = str(v).lower()
            elif isinstance(v, (list, tuple)):
                v = ",".join(str(x) for x in v)
            clean[k] = v
        if m.shop_id and "shop_id" not in clean:
            clean["shop_id"] = m.shop_id
        try:
            r = self.http.get(f"{m.url}{path}", params=clean,
                              headers={"Authorization": m.api_key, "Accept": "application/json"})
        except httpx.HTTPError as e:
            raise MiraklError(f"{m.name}: cannot reach {m.url} ({type(e).__name__}). "
                              "Check the URL: it is your marketplace's Mirakl address, e.g. "
                              "https://xxxx.mirakl.net.") from None
        if r.status_code == 401:
            raise MiraklError(f"{m.name}: API key refused (401). Create a new key in the back office.")
        if r.status_code == 403:
            raise MiraklError(f"{m.name}: this key may not call {path} (403).")
        if r.status_code == 429:
            raise MiraklError(f"{m.name}: rate limit hit; retry after {r.headers.get('Retry-After', '?')} s.")
        if r.status_code == 404:
            return {}
        if r.status_code >= 400:
            raise MiraklError(f"{m.name}: Mirakl error {r.status_code}: {r.text[:300]}")
        data = r.json() if r.content else {}
        return data if self.keep_pii else strip_pii(data)
