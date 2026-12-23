"""Shared user provisioning and profile/address service functions."""

import secrets
import uuid

from sqlalchemy import select, update
from sqlalchemy.orm import Session, selectinload

from app.core.cities import resolve_city
from app.core.security import create_access_token, hash_password
from app.models.commerce import Cart
from app.models.user import Address, User, UserProfile
from app.services.allergens import normalize_allergens, normalize_diet


def create_user_account(
    db: Session,
    *,
    email: str,
    password: str,
    full_name: str,
    diet: str,
    allergens: list[str],
    default_budget: int | None,
    default_city: str,
    is_eval_user: bool = False,
) -> User:
    """Create a user, profile, default city address, and empty cart atomically."""
    canonical_city, lat, lng = resolve_city(default_city)
    user = User(
        email=email.strip().lower(),
        password_hash=hash_password(password),
        is_eval_user=is_eval_user,
    )
    db.add(user)
    db.flush()

    profile = UserProfile(
        user_id=user.id,
        full_name=full_name,
        diet=normalize_diet(diet),
        allergens=normalize_allergens(allergens),
        default_budget=default_budget,
        default_city=canonical_city,
    )
    address = Address(
        user_id=user.id,
        label="Home",
        city=canonical_city,
        street=f"{canonical_city} Central",
        lat=lat,
        lng=lng,
        is_default=True,
    )
    cart = Cart(user_id=user.id, version=1)
    db.add_all([profile, address, cart])
    db.commit()

    return db.scalar(
        select(User)
        .options(selectinload(User.profile), selectinload(User.addresses))
        .where(User.id == user.id)
    )  # type: ignore[return-value]


def create_eval_user_and_token(
    db: Session,
    *,
    diet: str,
    allergens: list[str],
    city: str,
    budget: int | None,
) -> str:
    """Provision an isolated synthetic evaluation user and return a signed JWT."""
    uid_hex = uuid.uuid4().hex[:12]
    eval_email = f"eval_{uid_hex}@eval.twiggygenie.local"
    random_pw = secrets.token_urlsafe(24)
    user = create_user_account(
        db,
        email=eval_email,
        password=random_pw,
        full_name=f"Eval User {uid_hex}",
        diet=diet,
        allergens=allergens,
        default_budget=budget,
        default_city=city,
        is_eval_user=True,
    )
    return create_access_token(user.id)


def set_default_address(db: Session, user_id: uuid.UUID, address_id: uuid.UUID) -> Address | None:
    """Ensure only the specified user-owned address is marked default."""
    target = db.scalar(select(Address).where(Address.id == address_id, Address.user_id == user_id))
    if not target:
        return None
    db.execute(update(Address).where(Address.user_id == user_id).values(is_default=False))
    target.is_default = True
    db.commit()
    db.refresh(target)
    return target
