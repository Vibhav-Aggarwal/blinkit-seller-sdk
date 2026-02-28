"""Blinkit Seller Hub API client."""

from __future__ import annotations

import logging
from typing import Any

from blinkit_seller.auth import (
    SELLER_API_BASE,
    BrowserAuth,
    CookieAuth,
)
from blinkit_seller.models import AuthTokens, Inventory, Payout, SalesMetrics

logger = logging.getLogger(__name__)


class BlinkitSeller:
    """Client for Blinkit Seller Hub API.

    Usage with pre-extracted tokens (lightweight, may hit Cloudflare):
        seller = BlinkitSeller.from_tokens(
            access_token="v2::...",
            refresh_token="...",
        )
        inventory = await seller.get_inventory()

    Usage with browser auth (reliable, bypasses Cloudflare):
        seller = BlinkitSeller.from_browser(headless=True)
        await seller.login(phone="9876543210")
        inventory = await seller.get_inventory()
    """

    def __init__(self, auth: CookieAuth | BrowserAuth):
        self._auth = auth
        self._browser_auth: BrowserAuth | None = None
        if isinstance(auth, BrowserAuth):
            self._browser_auth = auth

    @classmethod
    def from_tokens(
        cls,
        access_token: str,
        refresh_token: str,
        user_id: str = "",
        device_id: str = "",
    ) -> BlinkitSeller:
        """Create client with pre-extracted tokens."""
        auth = CookieAuth(
            access_token=access_token,
            refresh_token=refresh_token,
            user_id=user_id,
            device_id=device_id,
        )
        return cls(auth)

    @classmethod
    def from_browser(cls, headless: bool = True) -> BlinkitSeller:
        """Create client that uses Playwright browser (bypasses Cloudflare)."""
        auth = BrowserAuth(headless=headless)
        return cls(auth)

    @classmethod
    def from_saved_session(cls) -> BlinkitSeller:
        """Load from previously saved session file (~/.blinkit_session.json)."""
        auth = CookieAuth.load()
        return cls(auth)

    async def login(self, phone: str, otp_callback=None) -> AuthTokens:
        """Login via browser (only works with from_browser)."""
        if not self._browser_auth:
            raise RuntimeError("login() only works with from_browser(). Use from_tokens() for token-based auth.")
        cookie_auth = await self._browser_auth.login(phone, otp_callback)
        self._auth = cookie_auth
        return AuthTokens(
            access_token=cookie_auth.access_token,
            refresh_token=cookie_auth.refresh_token,
            user_id=cookie_auth.user_id,
            device_id=cookie_auth.device_id,
        )

    async def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        """Make an authenticated API request."""
        url = f"{SELLER_API_BASE}{path}"

        if self._browser_auth and self._browser_auth._page:
            resp = await self._browser_auth.make_request(method, url, **kwargs)
        else:
            import httpx
            if not isinstance(self._auth, CookieAuth):
                raise RuntimeError("No active session. Login first.")
            async with httpx.AsyncClient(
                headers=self._auth.seller_headers(),
                cookies=self._auth.seller_cookies(),
            ) as client:
                resp = await client.request(method, url, **kwargs)

        if resp.status_code == 401:
            raise PermissionError(f"Auth failed ({resp.status_code}). Token may be expired or Cloudflare blocked. Use from_browser() for reliable access.")
        if resp.status_code == 403:
            raise PermissionError("Cloudflare blocked the request. Use from_browser() instead of from_tokens().")
        resp.raise_for_status()
        return resp.json()

    # ── Inventory ──

    async def get_inventory(
        self, sort: str = "newest_first", page: int = 0
    ) -> list[Inventory]:
        """Get inventory list."""
        data = await self._request(
            "GET",
            f"/inventories/v1/view?sort={sort}&secondary_sort=last_7_days&page={page}",
        )
        # Response: {"status":1, "data": {"page":0, "data": [{"item_details":{...}, ...}]}}
        inner = data.get("data", {})
        if isinstance(inner, dict):
            items = inner.get("data", [])
        else:
            items = inner
        if isinstance(items, list):
            return [Inventory(raw=item, **_pick_inventory_fields(item)) for item in items]
        return [Inventory(raw=data)]

    async def get_inventory_filters(self) -> dict[str, Any]:
        """Get available inventory filters."""
        return await self._request("GET", "/inventories/v1/filters")

    # ── Sales Performance ──

    async def get_sales_metrics(self) -> SalesMetrics:
        """Get sales performance metrics."""
        data = await self._request("GET", "/sales/performance/metrics")
        return SalesMetrics(raw=data)

    async def get_sales_filters(self) -> dict[str, Any]:
        """Get available sales filters."""
        return await self._request("GET", "/sales/performance/filters")

    async def get_product_performance(self) -> dict[str, Any]:
        """Get per-product sales performance."""
        return await self._request("GET", "/sales/products/performance")

    # ── Billing ──

    async def get_current_payout(self) -> Payout:
        """Get current billing/payout cycle."""
        data = await self._request("GET", "/billing/payouts/current-cycle")
        # Response: {"status":1, "data": [{...}]}
        inner = data.get("data", data)
        if isinstance(inner, list) and inner:
            return Payout(raw=inner[0])
        return Payout(raw=inner if isinstance(inner, dict) else data)

    async def get_past_payouts(
        self, start_date: int, end_date: int
    ) -> list[Payout]:
        """Get past payout cycles (dates as Unix timestamps in seconds)."""
        data = await self._request(
            "GET",
            f"/billing/payouts/past-cycles?start_date={start_date}&end_date={end_date}",
        )
        cycles = data.get("data", data.get("cycles", []))
        if isinstance(cycles, list):
            return [Payout(raw=c) for c in cycles]
        return [Payout(raw=data)]

    # ── Config ──

    async def get_app_config(self) -> dict[str, Any]:
        """Get Seller Hub app configuration."""
        return await self._request("GET", "/app/config")

    # ── Cleanup ──

    async def close(self) -> None:
        """Close browser if using browser auth."""
        if self._browser_auth:
            await self._browser_auth.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()


def _parse_rupee(val: Any) -> float:
    """Parse '₹699.00' or numeric to float."""
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, str):
        cleaned = val.replace("₹", "").replace(",", "").strip()
        try:
            return float(cleaned)
        except ValueError:
            return 0
    return 0


def _pick_inventory_fields(item: dict) -> dict:
    """Extract known fields from raw inventory item.

    Structure: {"item_details": {...}, "pricing": {"mrp": "₹799.00", ...}, "stock_on_hand": {...}}
    """
    details = item.get("item_details", {})
    pricing = item.get("pricing", {})
    stock = item.get("stock_on_hand", {})
    flat = {**item, **details, **pricing, **stock}
    result = {}
    for k in ("item_id", "product_id", "upc"):
        if k in flat:
            result[k] = flat[k]
    if "product_name" in flat:
        result["name"] = flat["product_name"]
    elif "name" in flat:
        result["name"] = flat["name"]
    if "mrp" in flat:
        result["mrp"] = _parse_rupee(flat["mrp"])
    if "selling_price" in flat:
        result["selling_price"] = _parse_rupee(flat["selling_price"])
    if "quantity" in flat:
        result["quantity"] = int(flat["quantity"]) if flat["quantity"] else 0
    elif "total" in flat:
        result["quantity"] = int(flat["total"]) if flat["total"] else 0
    if "asset_image" in flat:
        result["image_url"] = flat["asset_image"]
    elif "image_url" in flat:
        result["image_url"] = flat["image_url"]
    return result
