"""Authentication and session management for Blinkit APIs.

Blinkit's APIs are behind Cloudflare protection, so direct HTTP calls get blocked.
This module provides two auth strategies:

1. BrowserAuth (Playwright) - Launches a real browser, handles Cloudflare automatically.
   Reliable but heavier. Best for automation servers (n8n, OpenClaw).

2. CookieAuth - Uses pre-extracted cookies/tokens from a browser session.
   Lightweight but cookies expire. Best for quick scripts when you have fresh tokens.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx

logger = logging.getLogger(__name__)

# Blinkit Seller Hub constants
SELLER_HUB_BASE = "https://seller.blinkit.com"
SELLER_API_BASE = f"{SELLER_HUB_BASE}/seller-hub/api"
CLIENT_ID = "0d0b54c3-8d3a-48fc-a433-1648b22e7e8d"
APP_CLIENT = "seller-dashboard-web"

# Brand Central constants
BRAND_CENTRAL_BASE = "https://brands.blinkit.com"
ADS_API_BASE = f"{BRAND_CENTRAL_BASE}/adservice"
FIREBASE_API_KEY = "AIzaSyA258Mym_O68D-BQvoK8IUcTlyI0OrEFDQ"

SESSION_FILE = Path.home() / ".blinkit_session.json"


@dataclass
class CookieAuth:
    """Cookie-based auth using pre-extracted tokens.

    Usage:
        auth = CookieAuth(
            access_token="v2::...",
            refresh_token="...",
        )
        headers = auth.seller_headers()
    """

    access_token: str
    refresh_token: str
    user_id: str = ""
    device_id: str = ""
    cf_clearance: str = ""

    def seller_headers(self) -> dict[str, str]:
        """Headers for Seller Hub API calls."""
        return {
            "x-api-key": CLIENT_ID,
            "access_token": self.access_token,
            "app_client": APP_CLIENT,
            "Content-Type": "application/json",
        }

    def seller_cookies(self) -> dict[str, str]:
        """Cookies for Seller Hub requests."""
        cookies = {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
        }
        if self.user_id:
            cookies["user_id"] = self.user_id
        if self.device_id:
            cookies["device_id"] = self.device_id
        if self.cf_clearance:
            cookies["cf_clearance"] = self.cf_clearance
        return cookies

    def save(self, path: Path = SESSION_FILE) -> None:
        """Persist session to disk."""
        data = {
            "access_token": self.access_token,
            "refresh_token": self.refresh_token,
            "user_id": self.user_id,
            "device_id": self.device_id,
            "cf_clearance": self.cf_clearance,
        }
        path.write_text(json.dumps(data, indent=2))
        logger.info("Session saved to %s", path)

    @classmethod
    def load(cls, path: Path = SESSION_FILE) -> CookieAuth:
        """Load session from disk."""
        data = json.loads(path.read_text())
        return cls(**data)


@dataclass
class BrowserAuth:
    """Playwright-based auth that handles Cloudflare automatically.

    Launches a real Chromium browser, logs in via the Blinkit Seller Hub,
    and extracts cookies + tokens for API access.

    Usage:
        auth = BrowserAuth()
        await auth.login(phone="9876543210")
        # Now use auth.cookie_auth for API calls
    """

    headless: bool = True
    cookie_auth: CookieAuth | None = None
    _browser: Any = None
    _context: Any = None
    _page: Any = None

    async def login(self, phone: str, otp_callback=None) -> CookieAuth:
        """Login to Blinkit Seller Hub via browser.

        Args:
            phone: Phone number registered with Blinkit.
            otp_callback: Async callable that returns the OTP string.
                          If None, will prompt on stdin.
        """
        from playwright.async_api import async_playwright

        pw = await async_playwright().start()
        self._browser = await pw.chromium.launch(headless=self.headless)
        self._context = await self._browser.new_context(
            user_agent=(
                "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
                "AppleWebKit/537.36 (KHTML, like Gecko) "
                "Chrome/131.0.0.0 Safari/537.36"
            )
        )
        self._page = await self._context.new_page()

        # Navigate to login
        await self._page.goto(f"{SELLER_HUB_BASE}/login")
        await self._page.wait_for_load_state("networkidle")

        # Enter phone number
        phone_input = self._page.locator('input[type="tel"], input[placeholder*="phone"], input[placeholder*="mobile"]')
        await phone_input.fill(phone)

        # Click send OTP / login button
        submit = self._page.locator('button:has-text("Send"), button:has-text("Login"), button:has-text("OTP")')
        await submit.first.click()
        await self._page.wait_for_timeout(2000)

        # Get OTP
        if otp_callback:
            otp = await otp_callback()
        else:
            otp = input("Enter OTP received on your phone: ")

        # Enter OTP
        otp_input = self._page.locator('input[type="tel"], input[placeholder*="OTP"], input[maxlength="6"]')
        await otp_input.fill(otp)

        # Submit OTP
        verify = self._page.locator('button:has-text("Verify"), button:has-text("Submit"), button:has-text("Login")')
        await verify.first.click()

        # Wait for dashboard
        await self._page.wait_for_url("**/dashboard/**", timeout=30000)
        logger.info("Login successful - on dashboard")

        # Extract tokens
        self.cookie_auth = await self._extract_tokens()
        self.cookie_auth.save()
        return self.cookie_auth

    async def _extract_tokens(self) -> CookieAuth:
        """Extract auth tokens from browser cookies and localStorage."""
        cookies = await self._context.cookies(SELLER_HUB_BASE)
        cookie_map = {c["name"]: c["value"] for c in cookies}

        return CookieAuth(
            access_token=cookie_map.get("access_token", ""),
            refresh_token=cookie_map.get("refresh_token", ""),
            user_id=cookie_map.get("user_id", ""),
            device_id=cookie_map.get("device_id", ""),
            cf_clearance=cookie_map.get("cf_clearance", ""),
        )

    async def make_request(self, method: str, url: str, **kwargs) -> httpx.Response:
        """Make an API request through the browser context (bypasses Cloudflare).

        Uses the browser's fetch() to make the request, which includes all
        Cloudflare tokens and cookies automatically.
        """
        if not self._page:
            raise RuntimeError("Not logged in. Call login() first.")

        body_js = json.dumps(kwargs.get("json")) if kwargs.get("json") else "undefined"

        js_code = f"""
        async () => {{
            const at = (await cookieStore.get('access_token'))?.value || '';
            const resp = await fetch("{url}", {{
                method: "{method}",
                headers: {{
                    "x-api-key": "{CLIENT_ID}",
                    "access_token": at,
                    "app_client": "{APP_CLIENT}",
                    "Content-Type": "application/json"
                }},
                credentials: "include",
                body: {body_js}
            }});
            const text = await resp.text();
            return {{ status: resp.status, body: text, headers: Object.fromEntries(resp.headers.entries()) }};
        }}
        """
        result = await self._page.evaluate(js_code)
        return _make_response(result, method, url)

    async def close(self) -> None:
        """Close the browser."""
        if self._browser:
            await self._browser.close()


def _make_response(result: dict, method: str = "GET", url: str = "") -> httpx.Response:
    """Convert browser fetch result to httpx.Response-like object."""
    # Strip content-encoding headers since the browser already decoded the body
    headers = {
        k: v for k, v in result.get("headers", {}).items()
        if k.lower() not in ("content-encoding", "content-length")
    }
    resp = httpx.Response(
        status_code=result["status"],
        content=result["body"].encode(),
        headers=headers,
        request=httpx.Request(method, url),
    )
    return resp
