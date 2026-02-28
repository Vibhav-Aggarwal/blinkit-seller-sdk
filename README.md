# blinkit-seller-sdk

Unofficial Python SDK for **Blinkit Seller Hub** and **Brand Central (Ads)** APIs.

> **Disclaimer**: This is an unofficial SDK based on reverse-engineered APIs.
> Blinkit does not provide official seller/advertiser APIs. Use at your own risk.
> APIs may change without notice.

## Features

- **Seller Hub API**: Inventory, Sales, Billing/Payouts, App Config
- **Brand Central API**: Campaigns, Performance, Advertiser Info
- **Cloudflare bypass**: Uses Playwright browser automation (Cloudflare blocks raw HTTP)
- **Dual auth modes**: Browser-based (reliable) or token-based (lightweight)
- **Async/await**: Built on httpx + Playwright for async Python

## Installation

```bash
pip install blinkit-seller-sdk

# Install Playwright browsers (one-time)
playwright install chromium
```

## Quick Start

### Browser Auth (Recommended - bypasses Cloudflare)

```python
import asyncio
from blinkit_seller import BlinkitSeller

async def main():
    seller = BlinkitSeller.from_browser(headless=True)
    await seller.login(phone="9876543210")

    # Get inventory
    inventory = await seller.get_inventory()
    for item in inventory:
        print(f"{item.name}: {item.quantity} units @ ₹{item.selling_price}")

    # Get current payout
    payout = await seller.get_current_payout()
    print(f"Payout: ₹{payout.amount} ({payout.status})")

    await seller.close()

asyncio.run(main())
```

### Token Auth (Lightweight - may hit Cloudflare)

```python
from blinkit_seller import BlinkitSeller

seller = BlinkitSeller.from_tokens(
    access_token="v2::your-access-token",
    refresh_token="your-refresh-token",
    user_id="your-user-id",
)
```

### Brand Central (Ads)

Brand Central uses Firebase Email Link (passwordless) auth:

```python
import asyncio
from blinkit_seller import BlinkitAds

async def main():
    async with BlinkitAds(headless=False) as ads:
        # Option 1: Two-step (sends magic link to email)
        await ads.login(email="your@email.com")
        # Check email, then:
        await ads.complete_login("https://brands.blinkit.com/auth/action?mode=signIn&oobCode=...")

        # Option 2: One-step (if you already have the magic link)
        # await ads.login(email="your@email.com", magic_link="https://...")

        info = await ads.get_advertiser_info()
        print(f"Advertiser: {info}")

        summary = await ads.get_performance_summary(
            from_date="2026-02-01",
            to_date="2026-02-28"
        )
        print(f"Performance: {summary}")

asyncio.run(main())
```

## API Reference

### BlinkitSeller

| Method | Description |
|--------|-------------|
| `get_inventory(sort, page)` | List inventory items |
| `get_inventory_filters()` | Get filter options |
| `get_sales_metrics()` | Sales performance overview |
| `get_product_performance()` | Per-product sales data |
| `get_current_payout()` | Current billing cycle |
| `get_past_payouts(start, end)` | Historical payouts |
| `get_app_config()` | Seller Hub configuration |

### BlinkitAds

| Method | Description |
|--------|-------------|
| `get_advertiser_info()` | Account details |
| `get_campaigns_config()` | Campaign configuration |
| `get_performance_summary(from_date, to_date)` | Ad performance data |
| `list_campaigns()` | All campaigns |

## Architecture

```
┌─────────────────────────────────────────┐
│            Your Python Code             │
│     (n8n / OpenClaw / custom script)    │
├─────────────────────────────────────────┤
│          blinkit-seller-sdk             │
│  ┌──────────┐  ┌──────────────────┐    │
│  │  Seller   │  │   Brand Central  │    │
│  │  Client   │  │   (Ads) Client   │    │
│  └────┬──────┘  └───────┬──────────┘    │
│       │                  │               │
│  ┌────┴──────────────────┴──────────┐   │
│  │        Auth Layer                │   │
│  │  BrowserAuth (Playwright)        │   │
│  │  CookieAuth  (httpx)            │   │
│  └──────────────────────────────────┘   │
├─────────────────────────────────────────┤
│     Playwright Chromium Browser         │
│     (handles Cloudflare, cookies)       │
└─────────────────────────────────────────┘
```

## Why Playwright?

Blinkit's APIs are behind Cloudflare protection. Direct HTTP requests
(curl, httpx, requests) get blocked with a 403 "Attention Required"
page. Playwright launches a real Chromium browser that handles
Cloudflare challenges automatically.

## Discovered API Endpoints

### Seller Hub (`seller.blinkit.com/seller-hub/api/`)

- `GET /app/config`
- `GET /inventories/v1/filters`
- `GET /inventories/v1/view`
- `GET /sales/performance/filters`
- `GET /sales/performance/metrics`
- `GET /sales/products/performance`
- `GET /billing/payouts/current-cycle`
- `GET /billing/payouts/past-cycles`
- `POST /tokens/rotate` (auth)

### Brand Central (`brands.blinkit.com/adservice/`)

- `GET /v1/advertisers`
- `GET /v2/campaigns/config`
- `GET /v1/coachmarks`
- `POST /v1/campaigns/performance-summary`

## License

MIT
