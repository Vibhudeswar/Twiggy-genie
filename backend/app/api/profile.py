"""User dietary/allergen profile and delivery address management endpoints."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import or_, select, update
from sqlalchemy.orm import Session

from app.api.deps import get_current_user
from app.core.cities import resolve_city
from app.core.database import get_db
from app.models.agent import AgentSession
from app.models.commerce import Cart, OrderConfirmation
from app.models.user import Address, User
from app.schemas.auth import (
    AddressCreateRequest,
    AddressOut,
    AddressUpdateRequest,
    ProfileOut,
    ProfileUpdateRequest,
)
from app.services.users import set_default_address

router = APIRouter(prefix="/api", tags=["profile"])


@router.get("/profile", response_model=ProfileOut)
def get_profile(current_user: User = Depends(get_current_user)) -> ProfileOut:
    """Get the authenticated user's dietary, allergen, and budget preferences."""
    return ProfileOut.model_validate(current_user.profile)


@router.put("/profile", response_model=ProfileOut)
def update_profile(
    payload: ProfileUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> ProfileOut:
    """Update authenticated user's profile preferences and invalidate stale confirmations."""
    profile = current_user.profile
    safety_changed = False

    if payload.full_name is not None:
        profile.full_name = payload.full_name
    if payload.diet is not None and payload.diet != profile.diet:
        profile.diet = payload.diet
        safety_changed = True
    if payload.allergens is not None and sorted(payload.allergens) != sorted(profile.allergens or []):
        profile.allergens = payload.allergens
        safety_changed = True
    if "default_budget" in payload.model_fields_set:
        old_budget = profile.default_budget
        new_budget = payload.default_budget
        if new_budget != old_budget and (new_budget is not None and (old_budget is None or new_budget < old_budget)):
            safety_changed = True
        profile.default_budget = new_budget
    if payload.default_city is not None:
        canonical_city, _, _ = resolve_city(payload.default_city)
        if canonical_city != profile.default_city:
            safety_changed = True
        profile.default_city = canonical_city

    if safety_changed:
        # Invalidate pending order confirmations when dietary/allergen safety rules change
        db.execute(
            update(AgentSession)
            .where(AgentSession.user_id == current_user.id)
            .values(pending_confirmation_id=None)
        )
        cart = db.scalar(select(Cart).where(Cart.user_id == current_user.id))
        if cart is not None:
            cart.version += 1

    db.add(profile)
    db.commit()
    db.refresh(profile)
    return ProfileOut.model_validate(profile)


@router.get("/addresses", response_model=list[AddressOut])
def list_addresses(
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[Address]:
    """List delivery addresses belonging strictly to the authenticated user."""
    rows = db.scalars(
        select(Address)
        .where(Address.user_id == current_user.id)
        .order_by(Address.is_default.desc(), Address.created_at.desc())
    ).all()
    return list(rows)


def _invalidate_pending_previews(db: Session, user_id: uuid.UUID) -> None:
    """Clear stale agent previews when delivery address changes.

    Note: `place_order` already enforces ADDRESS_CHANGED, PRICE_CHANGED, and full
    6-check Trust Layer revalidation against live address coordinates.
    """
    db.execute(
        update(AgentSession)
        .where(AgentSession.user_id == user_id)
        .values(pending_confirmation_id=None)
    )


@router.post("/addresses", response_model=AddressOut, status_code=status.HTTP_201_CREATED)
def create_address(
    payload: AddressCreateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Address:
    """Create a delivery address for the authenticated user."""
    canonical_city, default_lat, default_lng = resolve_city(payload.city)
    if payload.is_default:
        db.execute(
            update(Address).where(Address.user_id == current_user.id).values(is_default=False)
        )

    address = Address(
        user_id=current_user.id,
        label=payload.label.strip(),
        full_name=payload.full_name.strip(),
        phone=payload.phone.strip(),
        house_number=payload.house_number.strip(),
        building=payload.building.strip(),
        street=payload.street.strip(),
        area=payload.area.strip(),
        city=canonical_city,
        state=payload.state.strip(),
        pin_code=payload.pin_code.strip(),
        delivery_instructions=payload.delivery_instructions.strip(),
        lat=payload.lat if payload.lat is not None else default_lat,
        lng=payload.lng if payload.lng is not None else default_lng,
        is_default=payload.is_default,
    )
    db.add(address)
    _invalidate_pending_previews(db, current_user.id)
    db.commit()
    db.refresh(address)
    return address


@router.put("/addresses/{address_id}", response_model=AddressOut)
def update_address(
    address_id: uuid.UUID,
    payload: AddressUpdateRequest,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Address:
    """Update a user-owned delivery address (prevents IDOR)."""
    address = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == current_user.id)
    )
    if not address:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ADDRESS_NOT_FOUND", "message": "Address not found."},
        )

    if payload.label is not None:
        address.label = payload.label.strip()
    if payload.full_name is not None:
        address.full_name = payload.full_name.strip()
    if payload.phone is not None:
        address.phone = payload.phone.strip()
    if payload.house_number is not None:
        address.house_number = payload.house_number.strip()
    if payload.building is not None:
        address.building = payload.building.strip()
    if payload.street is not None:
        address.street = payload.street.strip()
    if payload.area is not None:
        address.area = payload.area.strip()
    if payload.city is not None:
        canonical_city, default_lat, default_lng = resolve_city(payload.city)
        address.city = canonical_city
        if payload.lat is None:
            address.lat = default_lat
        if payload.lng is None:
            address.lng = default_lng
    if payload.state is not None:
        address.state = payload.state.strip()
    if payload.pin_code is not None:
        address.pin_code = payload.pin_code.strip()
    if payload.delivery_instructions is not None:
        address.delivery_instructions = payload.delivery_instructions.strip()
    if payload.lat is not None:
        address.lat = payload.lat
    if payload.lng is not None:
        address.lng = payload.lng
    was_default = address.is_default
    if payload.is_default is True:
        db.execute(
            update(Address).where(Address.user_id == current_user.id).values(is_default=False)
        )
        address.is_default = True
    elif payload.is_default is False and was_default:
        replacement = db.scalar(
            select(Address)
            .where(Address.user_id == current_user.id, Address.id != address.id)
            .order_by(Address.created_at.desc())
        )
        if replacement is not None:
            address.is_default = False
            replacement.is_default = True
            db.add(replacement)
        else:
            # Always keep a default when this is the user's sole saved address
            address.is_default = True
    elif payload.is_default is False:
        address.is_default = False

    # Invalidate unused confirmations bound to this address (prevents silent same-fee edits before place_order)
    addr_match = OrderConfirmation.address_id == address.id
    if was_default:
        addr_match = or_(addr_match, OrderConfirmation.address_id.is_(None))
    db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == current_user.id,
            OrderConfirmation.used_at.is_(None),
            addr_match,
        )
        .values(address_invalidated=True)
    )
    db.add(address)
    _invalidate_pending_previews(db, current_user.id)
    db.commit()
    db.refresh(address)
    return address


@router.post("/addresses/{address_id}/default", response_model=AddressOut)
def make_default_address(
    address_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> Address:
    """Mark one user-owned address as the default delivery address."""
    updated = set_default_address(db, current_user.id, address_id)
    if not updated:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ADDRESS_NOT_FOUND", "message": "Address not found."},
        )
    _invalidate_pending_previews(db, current_user.id)
    db.commit()
    db.refresh(updated)
    return updated


@router.delete("/addresses/{address_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_address(
    address_id: uuid.UUID,
    current_user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> None:
    """Delete an address owned by the authenticated user (prevents IDOR)."""
    address = db.scalar(
        select(Address).where(Address.id == address_id, Address.user_id == current_user.id)
    )
    if not address:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail={"code": "ADDRESS_NOT_FOUND", "message": "Address not found."},
        )
    was_default = address.is_default
    # Invalidate every unused pending confirmation referencing this exact address
    # (and implicit-default NULL confirmations when deleting the default address)
    # BEFORE deleting it, in the same transaction.
    addr_match = OrderConfirmation.address_id == address.id
    if was_default:
        addr_match = or_(addr_match, OrderConfirmation.address_id.is_(None))
    db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.user_id == current_user.id,
            OrderConfirmation.used_at.is_(None),
            addr_match,
        )
        .values(address_invalidated=True)
    )
    db.delete(address)
    db.flush()
    if was_default:
        replacement = db.scalar(
            select(Address)
            .where(Address.user_id == current_user.id)
            .order_by(Address.created_at.desc())
        )
        if replacement is not None:
            replacement.is_default = True
            db.add(replacement)
    _invalidate_pending_previews(db, current_user.id)
    db.commit()
