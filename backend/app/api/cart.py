"""Shopping cart REST endpoints scoped to the authenticated user."""

import uuid

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.database import get_db
from app.models.user import User
from app.schemas.commerce import AddToCartRequest, CartOut, UpdateCartItemRequest
from app.services import commerce

router = APIRouter(prefix="/api/cart", tags=["cart"])


@router.get("", response_model=CartOut)
def get_cart(
    address_id: uuid.UUID | None = Query(default=None),
    max_budget: int | None = Query(default=None, ge=1),
    budget_strict: bool = Query(default=False),
    max_eta: int | None = Query(default=None, ge=1),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """View authenticated user's cart with pricing, ETA breakdown, and Trust Layer verdict."""
    return commerce.view_cart(
        db,
        current_user,
        address_id=address_id,
        max_budget=max_budget,
        budget_strict=budget_strict,
        max_eta=max_eta,
    )


@router.post("/items", response_model=CartOut)
def add_item(
    payload: AddToCartRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Add a dish to cart after validating open status, diet, allergens, and budget."""
    return commerce.add_to_cart(
        db,
        current_user,
        dish_id=payload.dish_id,
        quantity=payload.quantity,
        max_budget=payload.max_budget,
        budget_strict=payload.budget_strict,
        ignore_default_budget=payload.ignore_default_budget,
    )


@router.patch("/items/{dish_id}", response_model=CartOut)
def update_item(
    dish_id: str,
    payload: UpdateCartItemRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Update item quantity (0 removes item)."""
    return commerce.update_cart_item(db, current_user, dish_id=dish_id, quantity=payload.quantity)


@router.delete("/items/{dish_id}", response_model=CartOut)
def remove_item(
    dish_id: str,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Remove a dish from cart."""
    return commerce.remove_cart_item(db, current_user, dish_id=dish_id)


@router.delete("", response_model=CartOut)
def empty_cart(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> CartOut:
    """Clear all items from the user's cart."""
    return commerce.clear_cart(db, current_user)
