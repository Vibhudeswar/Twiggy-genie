"""Pydantic schemas for restaurants, menus, cart, order confirmations, and orders."""

from datetime import datetime
from typing import Literal
import uuid

from pydantic import BaseModel, Field

TrustStatus = Literal["PASS", "FAIL", "UNKNOWN"]


class TrustCheckOut(BaseModel):
    key: str  # dietary | allergen | budget | availability | dish_availability | eta
    label: str
    status: TrustStatus
    detail: str


class DishTrustReportOut(BaseModel):
    overall_status: TrustStatus
    dietary: TrustStatus
    allergen: TrustStatus
    budget: TrustStatus
    availability: TrustStatus
    dish_availability: TrustStatus = "UNKNOWN"
    eta_status: TrustStatus = "UNKNOWN"
    estimated_eta_minutes: int
    prep_minutes: int | None = None
    travel_minutes: int | None = None
    dispatch_buffer_minutes: int | None = None
    eta_source: str = "address"
    subtotal: int | None = None
    delivery_fee: int | None = None
    taxes: int = 0
    other_charges: int = 0
    total_with_delivery: int
    request_budget: int | None = None
    default_budget: int | None = None
    effective_budget: int | None = None
    budget_strict: bool = False
    budget_source: str = "none"
    recommendation_reason: str
    checks: list[TrustCheckOut] = Field(default_factory=list)


class DishOut(BaseModel):
    id: str
    restaurant_id: str
    name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    allergen_info_verified: bool
    price: int
    prep_minutes: int
    travel_minutes: int | None = None
    dispatch_buffer_minutes: int | None = None
    estimated_eta_minutes: int | None = None
    delivery_fee: int | None = None
    total_with_delivery: int | None = None
    is_available: bool = True
    rating: float
    is_safe_for_user: bool = True
    safety_warnings: list[str] = Field(default_factory=list)
    trust: DishTrustReportOut | None = None


class RestaurantOut(BaseModel):
    id: str
    name: str
    city: str
    cuisine: str
    description: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int
    distance_km: float
    delivery_fee: int
    estimated_eta_minutes: int
    prep_minutes: int | None = None
    travel_minutes: int | None = None
    dispatch_buffer_minutes: int | None = None
    eta_source: str = "address"
    matching_dish_count: int | None = None
    matching_dishes: list[DishOut] = Field(default_factory=list)


class MenuOut(BaseModel):
    restaurant: RestaurantOut
    dishes: list[DishOut]
    filtered_unsafe_count: int = 0


class AddToCartRequest(BaseModel):
    dish_id: str = Field(min_length=2, max_length=16)
    quantity: int = Field(default=1, ge=1, le=50)
    max_budget: int | None = Field(default=None, ge=1)
    budget_strict: bool = False
    ignore_default_budget: bool = False


class UpdateCartItemRequest(BaseModel):
    quantity: int = Field(ge=0, le=50)


class CartItemOut(BaseModel):
    id: uuid.UUID
    dish_id: str
    dish_name: str
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str] | None
    prep_minutes: int | None = None
    quantity: int
    unit_price: int
    line_total: int


class CartOut(BaseModel):
    cart_id: uuid.UUID
    restaurant_id: str | None
    restaurant_name: str | None
    version: int
    items: list[CartItemOut]
    subtotal: int
    delivery_fee: int
    taxes: int = 0
    other_charges: int = 0
    total_amount: int
    eta_minutes: int | None
    prep_minutes: int | None = None
    travel_minutes: int | None = None
    dispatch_buffer_minutes: int | None = None
    distance_km: float | None = None
    eta_source: str = "address"
    request_budget: int | None = None
    default_budget: int | None
    effective_budget: int | None = None
    budget_strict: bool = False
    exceeds_default_budget: bool
    trust: DishTrustReportOut | None = None


class PreviewOrderRequest(BaseModel):
    max_budget: int | None = Field(default=None, ge=1)
    budget_strict: bool = False
    max_eta: int | None = Field(default=None, ge=1)
    allow_over_default_budget: bool = False
    address_id: uuid.UUID | None = None


class OrderPreviewOut(BaseModel):
    confirmation_id: uuid.UUID
    restaurant_id: str
    restaurant_name: str
    cart_version: int
    items: list[CartItemOut]
    subtotal: int
    delivery_fee: int
    taxes: int = 0
    other_charges: int = 0
    total_amount: int
    eta_minutes: int
    prep_minutes: int | None = None
    travel_minutes: int | None = None
    dispatch_buffer_minutes: int | None = None
    distance_km: float | None = None
    eta_source: str = "address"
    request_budget: int | None = None
    default_budget: int | None = None
    effective_budget: int | None = None
    budget_strict: bool = False
    max_eta: int | None = None
    can_confirm: bool = False
    trust: DishTrustReportOut | None = None
    requires_high_value_confirm: bool
    exceeds_default_budget: bool
    delivery_address: dict | None = None
    expires_at: datetime


class PlaceOrderRequest(BaseModel):
    confirmation_id: uuid.UUID
    high_value_confirmed: bool = False


class CancelOrderRequest(BaseModel):
    reason: str = Field(default="Cancelled by user", max_length=255)


class OrderItemOut(BaseModel):
    dish_id: str
    dish_name: str
    quantity: int
    unit_price: int
    line_total: int


class OrderStatusEventOut(BaseModel):
    status: str
    note: str
    created_at: datetime


class OrderOut(BaseModel):
    id: uuid.UUID
    restaurant_id: str
    restaurant_name: str
    status: str
    subtotal: int
    delivery_fee: int
    taxes: int = 0
    other_charges: int = 0
    total_amount: int
    eta_minutes: int
    delivery_address: dict
    items: list[OrderItemOut]
    events: list[OrderStatusEventOut]
    created_at: datetime
    updated_at: datetime
