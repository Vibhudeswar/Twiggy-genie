"""Order preview, atomic confirmation placement, tracking, cancellation, and lifecycle simulator."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.config import get_settings
from app.core.database import get_db
from app.models.user import User
from app.schemas.commerce import (
    CancelOrderRequest,
    OrderOut,
    OrderPreviewOut,
    PlaceOrderRequest,
    PreviewOrderRequest,
)
from app.services import commerce

router = APIRouter(prefix="/api/orders", tags=["orders"])


@router.post("/preview", response_model=OrderPreviewOut)
def preview_order(
    payload: PreviewOrderRequest = PreviewOrderRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderPreviewOut:
    """Validate cart and issue a single-use, expiring confirmation_id."""
    return commerce.preview_order(
        db,
        current_user,
        max_budget=payload.max_budget,
        budget_strict=payload.budget_strict,
        max_eta=payload.max_eta,
        allow_over_default_budget=payload.allow_over_default_budget,
        address_id=payload.address_id,
    )


@router.post("", response_model=OrderOut, status_code=status.HTTP_201_CREATED)
def place_order(
    payload: PlaceOrderRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Atomically place an order using a valid confirmation_id."""
    return commerce.place_order(
        db,
        current_user,
        confirmation_id=payload.confirmation_id,
        high_value_confirmed=payload.high_value_confirmed,
    )


@router.get("", response_model=list[OrderOut])
def list_user_orders(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[OrderOut]:
    """List orders placed by the authenticated user."""
    return commerce.list_orders(db, current_user)


@router.get("/{order_id}", response_model=OrderOut)
def get_order(
    order_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Track status and event timeline of a user-owned order."""
    return commerce.track_order(db, current_user, order_id)


@router.post("/{order_id}/cancel", response_model=OrderOut)
def cancel_user_order(
    order_id: uuid.UUID,
    payload: CancelOrderRequest = CancelOrderRequest(),
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Cancel an order if it has not yet entered preparation."""
    return commerce.cancel_order(db, current_user, order_id, reason=payload.reason)


@router.post("/{order_id}/advance", response_model=OrderOut)
def advance_user_order(
    order_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> OrderOut:
    """Advance order to next lifecycle stage (controlled simulator)."""
    if not get_settings().enable_order_simulator:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail={"code": "SIMULATOR_DISABLED", "message": "Order lifecycle simulator is disabled."},
        )
    return commerce.advance_order_status(db, current_user, order_id)
