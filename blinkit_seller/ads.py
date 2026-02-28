"""Blinkit Brand Central / Ads API client."""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any

from blinkit_seller.auth import ADS_API_BASE, BRAND_CENTRAL_BASE, BrowserAuth
from blinkit_seller.models import Campaign

logger = logging.getLogger(__name__)


class BlinkitAds:
    """Client for Blinkit Brand Central (Ads) API.

    Brand Central uses Firebase Email Link (passwordless) auth.
    The login flow sends a magic link to your email.

    Usage:
        ads = BlinkitAds(headless=True)
        await ads.login(email="your@email.com")
        # Check your email for the sign-in link, then:
        await ads.complete_login("https://brands.blinkit.com/auth/action?mode=signIn&oobCode=...")
        info = await ads.get_advertiser_info()
    """

    def __init__(self, headless: bool = True):
        self._browser = BrowserAuth(headless=headless)
        self._page = None
        self._pw = None

    async def login(self, email: str, magic_link: str = "") -> dict[str, Any]:
        """Login to Brand Central via Firebase email link auth.

        Args:
            email: Your Brand Central email address.
            magic_link: If you already have the sign-in link from email,
                        pass it here for one-step login. Otherwise, call
                        this without magic_link to trigger the email, then
                        call complete_login() with the link from your email.
        """
        from playwright.async_api import async_playwright

        self._pw = await async_playwright().start()
        browser = await self._pw.chromium.launch(headless=self._browser.headless)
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

        if magic_link:
            # One-step login: set email in localStorage then navigate to magic link
            await self._page.goto(BRAND_CENTRAL_BASE)
            await self._page.wait_for_load_state("networkidle")
            await self._page.evaluate(
                f'localStorage.setItem("emailForSignIn", "{email}")'
            )
            await self._page.goto(magic_link)
            await self._page.wait_for_load_state("networkidle")
            await asyncio.sleep(5)
        else:
            # Two-step login: request magic link email
            await self._page.goto(f"{BRAND_CENTRAL_BASE}/login")
            await self._page.wait_for_load_state("networkidle")
            await asyncio.sleep(2)

            # Click Login button to show form
            login_btn = self._page.locator('button:has-text("Login")')
            if await login_btn.count() > 0:
                await login_btn.first.click()
                await asyncio.sleep(2)

            # Enter email
            email_input = self._page.locator(
                'input[placeholder="Email"], input[type="text"], input[type="email"]'
            )
            await email_input.first.fill(email)
            await asyncio.sleep(1)

            # Submit to send magic link
            submit = self._page.locator('button:has-text("Login")')
            await submit.first.click()
            await asyncio.sleep(3)
            logger.info("Magic link sent to %s. Call complete_login() with the link.", email)

        state = await self._page.evaluate("localStorage.getItem('state')")
        return json.loads(state) if state else {}

    async def complete_login(self, magic_link: str) -> dict[str, Any]:
        """Complete login with the magic link received via email.

        Args:
            magic_link: The sign-in URL from the email (contains oobCode).
        """
        if not self._page:
            raise RuntimeError("Call login(email=...) first to start the flow.")

        await self._page.goto(magic_link)
        await self._page.wait_for_load_state("networkidle")
        await asyncio.sleep(5)

        if "diy" not in self._page.url:
            raise RuntimeError(
                f"Login failed. URL: {self._page.url}. "
                "The magic link may have expired."
            )

        logger.info("Brand Central login successful")
        state = await self._page.evaluate("localStorage.getItem('state')")
        return json.loads(state) if state else {}

    async def _request(self, method: str, path: str, **kwargs) -> dict[str, Any]:
        """Make authenticated API request through the browser."""
        if not self._page:
            raise RuntimeError("Not logged in. Call login() first.")

        url = f"{ADS_API_BASE}{path}"
        body_js = json.dumps(kwargs.get("json")) if kwargs.get("json") else "undefined"

        # Brand Central uses 'firebase_user_token' header (NOT Authorization: Bearer)
        js_code = f"""
        async () => {{
            const state = JSON.parse(localStorage.getItem('state') || '{{}}');
            const token = state?.login?.token || '';
            const resp = await fetch("{url}", {{
                method: "{method}",
                headers: {{
                    "firebase_user_token": token,
                    "Content-Type": "application/json"
                }},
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
        self, from_date: str = "", to_date: str = "", campaign_types: list[str] | None = None
    ) -> dict[str, Any]:
        """Get campaign performance summary.

        Args:
            from_date: YYYY-MM-DD format
            to_date: YYYY-MM-DD format
            campaign_types: List of campaign type filters
        """
        payload: dict[str, Any] = {}
        if from_date:
            payload["from_date"] = from_date
        if to_date:
            payload["to_date"] = to_date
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
        if self._pw:
            await self._pw.stop()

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
