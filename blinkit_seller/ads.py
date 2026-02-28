"""Blinkit Brand Central / Ads API client."""

from __future__ import annotations

import json
import logging
from typing import Any

from blinkit_seller.auth import ADS_API_BASE, BRAND_CENTRAL_BASE, FIREBASE_API_KEY, BrowserAuth
from blinkit_seller.models import Campaign

logger = logging.getLogger(__name__)


class BlinkitAds:
    """Client for Blinkit Brand Central (Ads) API.

    Brand Central uses Firebase Authentication. The most reliable way to
    interact with it is through browser automation.

    Usage:
        ads = BlinkitAds(headless=True)
        await ads.login(email="your@email.com", password="...")
        campaigns = await ads.get_campaigns()
    """

    def __init__(self, headless: bool = True):
        self._browser = BrowserAuth(headless=headless)
        self._page = None

    async def login(self, email: str, password: str) -> dict[str, Any]:
        """Login to Brand Central via Firebase auth in browser."""
        from playwright.async_api import async_playwright

        pw = await async_playwright().start()
        browser = await pw.chromium.launch(headless=self._browser.headless)
        context = await browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        )
        self._page = await context.new_page()
        self._browser._browser = browser
        self._browser._context = context
        self._browser._page = self._page

        await self._page.goto(BRAND_CENTRAL_BASE)
        await self._page.wait_for_load_state("networkidle")

        # Fill email
        email_input = self._page.locator('input[type="email"], input[placeholder*="email"]')
        await email_input.fill(email)

        # Fill password
        pw_input = self._page.locator('input[type="password"]')
        await pw_input.fill(password)

        # Submit
        submit = self._page.locator('button[type="submit"], button:has-text("Login"), button:has-text("Sign")')
        await submit.first.click()

        # Wait for dashboard
        await self._page.wait_for_url("**/diy/**", timeout=30000)
        logger.info("Brand Central login successful")

        # Extract Firebase state
        state = await self._page.evaluate("localStorage.getItem('state')")
        return json.loads(state) if state else {}

    async def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        """Make authenticated API request through the browser."""
        if not self._page:
            raise RuntimeError("Not logged in. Call login() first.")

        url = f"{ADS_API_BASE}{path}"

        # Get current Firebase token from localStorage
        token = await self._page.evaluate("""
            () => {
                const state = JSON.parse(localStorage.getItem('state') || '{}');
                return state?.login?.token || '';
            }
        """)

        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
        }

        body_js = json.dumps(kwargs.get("json")) if kwargs.get("json") else "undefined"

        js_code = f"""
        async () => {{
            const resp = await fetch("{url}", {{
                method: "{method}",
                headers: {json.dumps(headers)},
                credentials: "include",
                body: {body_js}
            }});
            const text = await resp.text();
            return {{ status: resp.status, body: text }};
        }}
        """
        result = await self._page.evaluate(js_code)

        if result["status"] >= 400:
            raise RuntimeError(f"API error {result['status']}: {result['body'][:200]}")

        return json.loads(result["body"]) if result["body"] else {}

    # ── Advertisers ──

    async def get_advertiser_info(self) -> dict[str, Any]:
        """Get advertiser account info."""
        return await self._request("GET", "/v1/advertisers")

    # ── Campaigns ──

    async def get_campaigns_config(self) -> dict[str, Any]:
        """Get campaigns configuration."""
        return await self._request("GET", "/v2/campaigns/config")

    async def get_performance_summary(
        self, start_date: str = "", end_date: str = "", campaign_types: list[str] | None = None
    ) -> dict[str, Any]:
        """Get campaign performance summary.

        Args:
            start_date: YYYY-MM-DD format
            end_date: YYYY-MM-DD format
            campaign_types: List of campaign type filters
        """
        payload: dict[str, Any] = {}
        if start_date:
            payload["start_date"] = start_date
        if end_date:
            payload["end_date"] = end_date
        if campaign_types:
            payload["campaign_types"] = campaign_types
        return await self._request("POST", "/v1/campaigns/performance-summary", json=payload)

    async def list_campaigns(self) -> list[Campaign]:
        """List all campaigns (parsed from performance summary)."""
        data = await self.get_campaigns_config()
        campaigns = data.get("campaigns", data.get("data", []))
        if isinstance(campaigns, list):
            return [Campaign(raw=c, **_pick_campaign_fields(c)) for c in campaigns]
        return []

    # ── Cleanup ──

    async def close(self) -> None:
        """Close browser."""
        if self._browser._browser:
            await self._browser._browser.close()

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        await self.close()


def _pick_campaign_fields(item: dict) -> dict:
    """Extract known fields from raw campaign data."""
    return {
        k: item[k]
        for k in ("campaign_id", "name", "campaign_type", "status", "budget", "budget_consumed", "start_date", "end_date")
        if k in item
    }
