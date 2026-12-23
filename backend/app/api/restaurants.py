"""Restaurant discovery and menu REST endpoints."""

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.commerce import MenuOut, RestaurantOut
from app.services import commerce

router = APIRouter(prefix="/api/restaurants", tags=["restaurants"])


@router.get("", response_model=list[RestaurantOut])
def list_restaurants(
    city: str | None = Query(default=None),
    cuisine: str | None = Query(default=None),
    query: str | None = Query(default=None),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    diet_filter: str | None = Query(default=None, pattern="^(veg|jain|eggetarian|nonveg)$"),
    max_budget: int | None = Query(default=None, ge=1),
    budget_strict: bool = Query(default=False),
    min_rating: float | None = Query(default=None, ge=0, le=5),
    max_eta: int | None = Query(default=None, ge=1),
    open_only: bool = Query(default=True),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    sort_by: str | None = Query(default=None, pattern="^(rating|eta|delivery_fee|price_band)$"),
    limit: int = Query(default=20, ge=1, le=100),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[RestaurantOut]:
    """Search restaurants respecting user diet, allergens, budget, and delivery ETA."""
    return commerce.search_restaurants(
        db,
        current_user,
        city=city,
        cuisine=cuisine,
        query=query,
        veg_only=veg_only,
        jain_only=jain_only,
        diet_filter=diet_filter,
        max_budget=max_budget,
        budget_strict=budget_strict,
        min_rating=min_rating,
        max_eta=max_eta,
        open_only=open_only,
        min_spice=min_spice,
        max_spice=max_spice,
        sort_by=sort_by,
        limit=limit,
    )


@router.get("/{restaurant_id}", response_model=RestaurantOut)
def get_restaurant(
    restaurant_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RestaurantOut:
    """Get details and ETA for a specific restaurant."""
    return commerce.get_restaurant_details(db, current_user, restaurant_id)


@router.get("/{restaurant_id}/menu", response_model=MenuOut)
def get_restaurant_menu(
    restaurant_id: str,
    safe_only: bool = Query(default=True),
    veg_only: bool = Query(default=False),
    jain_only: bool = Query(default=False),
    min_spice: int | None = Query(default=None, ge=0, le=5),
    max_spice: int | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, ge=1),
    max_budget: int | None = Query(default=None, ge=1),
    budget_strict: bool = Query(default=False),
    max_eta: int | None = Query(default=None, ge=1),
    query: str | None = Query(default=None),
    sort_by: str | None = Query(default=None, pattern="^(price_asc|price_desc|rating|prep_minutes)$"),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> MenuOut:
    """Get a restaurant's menu filtered by safety policy and query parameters."""
    return commerce.get_menu(
        db,
        current_user,
        restaurant_id,
        safe_only=safe_only,
        veg_only=veg_only,
        jain_only=jain_only,
        min_spice=min_spice,
        max_spice=max_spice,
        max_price=max_price,
        max_budget=max_budget,
        budget_strict=budget_strict,
        max_eta=max_eta,
        query=query,
        sort_by=sort_by,
    )
