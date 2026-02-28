"""Data models for Blinkit API responses."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class Inventory(BaseModel):
    """Single inventory item."""

    item_id: int | None = None
    product_id: int | None = None
    name: str = ""
    mrp: float = 0
    selling_price: float = 0
    quantity: int = 0
    upc: str = ""
    image_url: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class Payout(BaseModel):
    """Payout cycle details."""

    cycle_id: str = ""
    amount: float = 0
    status: str = ""
    start_date: datetime | None = None
    end_date: datetime | None = None
    raw: dict[str, Any] = Field(default_factory=dict)


class SalesMetrics(BaseModel):
    """Sales performance metrics."""

    total_orders: int = 0
    total_revenue: float = 0
    units_sold: int = 0
    raw: dict[str, Any] = Field(default_factory=dict)


class Campaign(BaseModel):
    """Ad campaign details."""

    campaign_id: str = ""
    name: str = ""
    campaign_type: str = ""
    status: str = ""
    budget: float = 0
    budget_consumed: float = 0
    start_date: str = ""
    end_date: str = ""
    raw: dict[str, Any] = Field(default_factory=dict)


class AuthTokens(BaseModel):
    """Authentication tokens for Seller Hub."""

    access_token: str
    refresh_token: str
    user_id: str = ""
    device_id: str = ""
    access_token_expiry: datetime | None = None
    refresh_token_expiry: datetime | None = None
