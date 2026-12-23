"""Unified Commerce Service shared by REST API, Remote MCP Server, and Genie AI Agent."""

from datetime import datetime, timedelta, timezone
import uuid

from sqlalchemy import delete, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, selectinload

from app.core.cities import resolve_city
from app.models.agent import AgentSession
from app.models.catalog import Dish, Restaurant
from app.models.commerce import (
    Cart,
    CartItem,
    Order,
    OrderConfirmation,
    OrderItem,
    OrderStatusEvent,
)
from app.models.user import Address, User
from app.schemas.commerce import (
    CartItemOut,
    CartOut,
    DishOut,
    DishTrustReportOut,
    MenuOut,
    OrderItemOut,
    OrderOut,
    OrderPreviewOut,
    OrderStatusEventOut,
    RestaurantOut,
)
from app.services.allergens import normalize_allergens
from app.services.eta import (
    compute_delivery_fee,
    compute_eta_breakdown,
    compute_road_distance_km,
)
from app.services.policy import (
    HIGH_VALUE_THRESHOLD_INR,
    DomainPolicyError,
    build_dish_trust_report,
    build_order_trust_report,
    check_restaurant_open,
    enforce_budget,
    enforce_dish_safety,
    enforce_high_value_guard,
    enforce_trust_report_pass,
    evaluate_dish_policy,
    is_within_budget,
)

CONFIRMATION_TTL_MINUTES = 5
VALID_TRANSITIONS: dict[str, str] = {
    "PLACED": "ACCEPTED",
    "ACCEPTED": "PREPARING",
    "PREPARING": "OUT_FOR_DELIVERY",
    "OUT_FOR_DELIVERY": "DELIVERED",
}
CANCELLABLE_STATUSES = frozenset({"PLACED", "ACCEPTED"})


def _as_utc(dt: datetime) -> datetime:
    return dt if dt.tzinfo is not None else dt.replace(tzinfo=timezone.utc)


def _clear_pending_confirmations(db: Session, user_id: uuid.UUID) -> None:
    """Clear stale chat confirmation pointers whenever cart, profile, or address changes."""
    db.execute(
        update(AgentSession)
        .where(AgentSession.user_id == user_id)
        .values(pending_confirmation_id=None)
    )


def _address_to_snapshot(addr: Address) -> dict:
    return {
        "id": str(addr.id),
        "label": addr.label,
        "full_name": addr.full_name or "",
        "phone": addr.phone or "",
        "house_number": addr.house_number or "",
        "building": addr.building or "",
        "street": addr.street,
        "area": addr.area or "",
        "city": addr.city,
        "state": addr.state or "",
        "pin_code": addr.pin_code or "",
        "delivery_instructions": addr.delivery_instructions or "",
        "lat": addr.lat,
        "lng": addr.lng,
    }


def _get_user_delivery_address(
    user: User,
    target_city: str | None = None,
    *,
    address_id: uuid.UUID | None = None,
) -> dict:
    """Resolve user's selected or default delivery address, falling back to city centroid."""
    addresses = user.addresses or []
    if address_id is not None:
        for addr in addresses:
            if addr.id == address_id:
                return _address_to_snapshot(addr)
        raise DomainPolicyError(
            "ADDRESS_NOT_FOUND",
            "Selected delivery address was not found in your account.",
            status_code=404,
        )

    if target_city:
        city_lower = target_city.strip().lower()
        for addr in addresses:
            if addr.city.lower() == city_lower and addr.is_default:
                return _address_to_snapshot(addr)
        for addr in addresses:
            if addr.city.lower() == city_lower:
                return _address_to_snapshot(addr)
        canonical, lat, lng = resolve_city(target_city)
        return {
            "label": "City Center",
            "full_name": "",
            "phone": "",
            "house_number": "",
            "building": "",
            "street": f"{canonical} Central",
            "area": "",
            "city": canonical,
            "state": "",
            "pin_code": "",
            "delivery_instructions": "",
            "lat": lat,
            "lng": lng,
        }

    for addr in addresses:
        if addr.is_default:
            return _address_to_snapshot(addr)
    if addresses:
        return _address_to_snapshot(addresses[0])

    city = user.profile.default_city if user.profile else "Bengaluru"
    canonical, lat, lng = resolve_city(city)
    return {
        "label": "City Center",
        "full_name": "",
        "phone": "",
        "house_number": "",
        "building": "",
        "street": f"{canonical} Central",
        "area": "",
        "city": canonical,
        "state": "",
        "pin_code": "",
        "delivery_instructions": "",
        "lat": lat,
        "lng": lng,
    }


def _dish_to_out(
    dish: Dish,
    restaurant: Restaurant,
    *,
    effective_diet: str,
    effective_allergens: list[str],
    dist_km: float,
    delivery_fee: int,
    has_explicit_addr: bool,
    request_budget: int | None = None,
    default_budget: int | None = None,
    budget_strict: bool = False,
    max_eta: int | None = None,
    is_safe: bool | None = None,
    warnings: list[str] | None = None,
) -> DishOut:
    if is_safe is None or warnings is None:
        is_safe, warnings = evaluate_dish_policy(
            user_diet=effective_diet,
            user_allergens=effective_allergens,
            dish=dish,
        )
    eta_bd = compute_eta_breakdown(dish.prep_minutes, dist_km)
    eta_source = "address" if has_explicit_addr else "city_center"
    trust_data = build_dish_trust_report(
        user_diet=effective_diet,
        user_allergens=effective_allergens,
        dish=dish,
        restaurant=restaurant,
        delivery_fee=delivery_fee,
        eta_minutes=eta_bd["eta_minutes"],
        has_explicit_address=has_explicit_addr,
        request_budget=request_budget,
        default_budget=default_budget,
        budget_strict=budget_strict,
        max_eta=max_eta,
        prep_minutes=eta_bd["prep_minutes"],
        travel_minutes=eta_bd["travel_minutes"],
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"],
        eta_source=eta_source,
    )
    return DishOut(
        id=dish.id,
        restaurant_id=dish.restaurant_id,
        name=dish.name,
        veg_type=dish.veg_type,
        jain_friendly=dish.jain_friendly,
        spice_level=dish.spice_level,
        allergens=dish.allergens,
        allergen_info_verified=dish.allergen_info_verified,
        price=dish.price,
        prep_minutes=eta_bd["prep_minutes"],
        travel_minutes=eta_bd["travel_minutes"],
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"],
        estimated_eta_minutes=eta_bd["eta_minutes"],
        delivery_fee=delivery_fee,
        total_with_delivery=int(dish.price) + int(delivery_fee),
        is_available=bool(restaurant.is_open and dish.price is not None and dish.price > 0),
        rating=dish.rating,
        is_safe_for_user=is_safe,
        safety_warnings=warnings,
        trust=DishTrustReportOut.model_validate(trust_data),
    )


def _restaurant_to_out(
    r: Restaurant,
    user: User,
    *,
    prep_minutes: int = 15,
    matching_dish_count: int | None = None,
    matching_dishes: list[DishOut] | None = None,
) -> RestaurantOut:
    addr = _get_user_delivery_address(user, r.city)
    has_explicit_addr = addr.get("label") != "City Center"
    dist_km = compute_road_distance_km(r.lat, r.lng, addr["lat"], addr["lng"])
    fee = compute_delivery_fee(dist_km)
    eta_bd = compute_eta_breakdown(prep_minutes, dist_km)
    return RestaurantOut(
        id=r.id,
        name=r.name,
        city=r.city,
        cuisine=r.cuisine,
        description=r.description,
        lat=r.lat,
        lng=r.lng,
        rating=r.rating,
        open_hours=r.open_hours,
        is_open=r.is_open,
        price_band=r.price_band,
        distance_km=dist_km,
        delivery_fee=fee,
        estimated_eta_minutes=eta_bd["eta_minutes"],
        prep_minutes=eta_bd["prep_minutes"],
        travel_minutes=eta_bd["travel_minutes"],
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"],
        eta_source="address" if has_explicit_addr else "city_center",
        matching_dish_count=matching_dish_count,
        matching_dishes=matching_dishes or [],
    )


def _build_items_snapshot(cart: Cart) -> list[dict]:
    return sorted(
        [
            {
                "dish_id": it.dish_id,
                "quantity": int(it.quantity),
                "unit_price": int(it.dish.price),
            }
            for it in cart.items
        ],
        key=lambda x: x["dish_id"],
    )


def search_restaurants(
    db: Session,
    user: User,
    *,
    city: str | None = None,
    cuisine: str | None = None,
    query: str | None = None,
    veg_only: bool = False,
    jain_only: bool = False,
    diet_filter: str | None = None,
    max_budget: int | None = None,
    budget_strict: bool = False,
    min_rating: float | None = None,
    max_eta: int | None = None,
    open_only: bool = True,
    min_spice: int | None = None,
    max_spice: int | None = None,
    extra_allergens: list[str] | None = None,
    sort_by: str | None = None,
    include_matching_dishes: bool = False,
    matching_dish_limit: int = 3,
    limit: int = 20,
) -> list[RestaurantOut]:
    """Discover restaurants filtered by city, cuisine, diet/allergens, budget, rating, spice, and ETA."""
    effective_city = city or (user.profile.default_city if user.profile else "Bengaluru")
    canonical_city, _, _ = resolve_city(effective_city)

    base_diet = user.profile.diet
    if diet_filter == "jain" or jain_only:
        effective_diet = "jain"
    elif diet_filter == "veg" or (veg_only and base_diet in ("nonveg", "eggetarian")):
        effective_diet = "veg"
    elif diet_filter == "eggetarian" and base_diet == "nonveg":
        effective_diet = "eggetarian"
    else:
        effective_diet = base_diet

    user_allergens = normalize_allergens(list(user.profile.allergens or []) + list(extra_allergens or []))

    stmt = (
        select(Restaurant)
        .options(selectinload(Restaurant.dishes))
        .where(Restaurant.city == canonical_city)
    )
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if cuisine:
        stmt = stmt.where(Restaurant.cuisine.ilike(f"%{cuisine.strip()}%"))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)

    q_str = query.strip().lower() if query else ""
    restaurants = db.scalars(stmt.order_by(Restaurant.rating.desc())).all()
    addr = _get_user_delivery_address(user, canonical_city)
    has_explicit_addr = addr.get("label") != "City Center"
    eta_source = "address" if has_explicit_addr else "city_center"
    default_budget = user.profile.default_budget if user.profile else None
    results: list[RestaurantOut] = []

    for r in restaurants:
        dist_km = compute_road_distance_km(r.lat, r.lng, addr["lat"], addr["lng"])
        fee = compute_delivery_fee(dist_km)
        rest_matches_query = bool(q_str) and (q_str in r.name.lower() or q_str in r.cuisine.lower())

        safe_dishes: list[tuple[Dish, dict[str, int]]] = []
        for d in r.dishes:
            safe, _ = evaluate_dish_policy(
                user_diet=effective_diet,
                user_allergens=user_allergens,
                dish=d,
            )
            if not safe:
                continue
            if diet_filter == "nonveg" and d.veg_type != "nonveg":
                continue
            if diet_filter == "eggetarian" and d.veg_type != "egg":
                continue
            if q_str and not rest_matches_query and q_str not in d.name.lower():
                continue
            if max_budget is not None and not is_within_budget(d.price + fee, max_budget, strict=budget_strict):
                continue
            if min_spice is not None and d.spice_level < min_spice:
                continue
            if max_spice is not None and d.spice_level > max_spice:
                continue
            eta_bd = compute_eta_breakdown(d.prep_minutes, dist_km)
            if max_eta is not None and eta_bd["eta_minutes"] > max_eta:
                continue
            safe_dishes.append((d, eta_bd))

        if not safe_dishes:
            continue

        # Consistent restaurant ETA anchored to the fastest matching safe dish
        safe_dishes_sorted = sorted(
            safe_dishes,
            key=lambda pair: (-pair[0].rating, pair[1]["eta_minutes"], pair[0].price),
        )
        fastest_pair = min(safe_dishes, key=lambda pair: (pair[1]["eta_minutes"], pair[0].price))
        fastest_bd = fastest_pair[1]

        matched_outs: list[DishOut] = []
        if include_matching_dishes:
            for d_obj, _ in safe_dishes_sorted[:matching_dish_limit]:
                matched_outs.append(
                    _dish_to_out(
                        d_obj,
                        r,
                        effective_diet=effective_diet,
                        effective_allergens=user_allergens,
                        dist_km=dist_km,
                        delivery_fee=fee,
                        has_explicit_addr=has_explicit_addr,
                        request_budget=max_budget,
                        default_budget=default_budget,
                        budget_strict=budget_strict,
                        max_eta=max_eta,
                        is_safe=True,
                        warnings=[],
                    )
                )

        results.append(
            RestaurantOut(
                id=r.id,
                name=r.name,
                city=r.city,
                cuisine=r.cuisine,
                description=r.description,
                lat=r.lat,
                lng=r.lng,
                rating=r.rating,
                open_hours=r.open_hours,
                is_open=r.is_open,
                price_band=r.price_band,
                distance_km=dist_km,
                delivery_fee=fee,
                estimated_eta_minutes=fastest_bd["eta_minutes"],
                prep_minutes=fastest_bd["prep_minutes"],
                travel_minutes=fastest_bd["travel_minutes"],
                dispatch_buffer_minutes=fastest_bd["dispatch_buffer_minutes"],
                eta_source=eta_source,
                matching_dish_count=len(safe_dishes),
                matching_dishes=matched_outs,
            )
        )

    if sort_by == "eta":
        results.sort(key=lambda x: (x.estimated_eta_minutes, -x.rating))
    elif sort_by == "delivery_fee":
        results.sort(key=lambda x: (x.delivery_fee, -x.rating))
    elif sort_by == "price_band":
        results.sort(key=lambda x: (x.price_band, -x.rating))
    elif sort_by == "rating":
        results.sort(key=lambda x: (-x.rating, x.estimated_eta_minutes))

    return results[:limit]


def get_restaurant_details(db: Session, user: User, restaurant_id: str) -> RestaurantOut:
    """Fetch single restaurant metadata with deterministic ETA and delivery fee."""
    r = db.scalar(select(Restaurant).options(selectinload(Restaurant.dishes)).where(Restaurant.id == restaurant_id))
    if not r:
        raise DomainPolicyError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{restaurant_id}' does not exist.",
            status_code=404,
        )
    fastest_prep = min((d.prep_minutes for d in r.dishes), default=15)
    return _restaurant_to_out(r, user, prep_minutes=fastest_prep)


def get_menu(
    db: Session,
    user: User,
    restaurant_id: str,
    *,
    safe_only: bool = True,
    veg_only: bool = False,
    jain_only: bool = False,
    min_spice: int | None = None,
    max_spice: int | None = None,
    max_price: int | None = None,
    max_budget: int | None = None,
    budget_strict: bool = False,
    max_eta: int | None = None,
    extra_allergens: list[str] | None = None,
    query: str | None = None,
    sort_by: str | None = None,
) -> MenuOut:
    """Fetch a restaurant's menu filtered by safety policy and user query constraints."""
    r = db.scalar(select(Restaurant).options(selectinload(Restaurant.dishes)).where(Restaurant.id == restaurant_id))
    if not r:
        raise DomainPolicyError(
            "RESTAURANT_NOT_FOUND",
            f"Restaurant '{restaurant_id}' does not exist.",
            status_code=404,
        )

    base_diet = user.profile.diet
    effective_diet = "jain" if jain_only else ("veg" if (veg_only and base_diet in ("nonveg", "eggetarian")) else base_diet)
    user_allergens = normalize_allergens(list(user.profile.allergens or []) + list(extra_allergens or []))
    addr = _get_user_delivery_address(user, r.city)
    has_explicit_addr = addr.get("label") != "City Center"
    dist_km = compute_road_distance_km(r.lat, r.lng, addr["lat"], addr["lng"])
    delivery_fee = compute_delivery_fee(dist_km)
    default_budget = user.profile.default_budget if user.profile else None

    dishes_out: list[DishOut] = []
    filtered_unsafe = 0

    if sort_by == "price_desc":
        ordered_dishes = sorted(r.dishes, key=lambda x: (-x.price, -x.rating))
    elif sort_by == "rating":
        ordered_dishes = sorted(r.dishes, key=lambda x: (-x.rating, x.price))
    elif sort_by == "prep_minutes":
        ordered_dishes = sorted(r.dishes, key=lambda x: (x.prep_minutes, x.price))
    else:
        ordered_dishes = sorted(r.dishes, key=lambda x: (x.price, -x.rating))

    for d in ordered_dishes:
        is_safe, warnings = evaluate_dish_policy(
            user_diet=effective_diet,
            user_allergens=user_allergens,
            dish=d,
        )
        if not is_safe:
            filtered_unsafe += 1
            if safe_only:
                continue

        if jain_only and (d.veg_type != "veg" or not d.jain_friendly):
            continue
        if min_spice is not None and d.spice_level < min_spice:
            continue
        if max_spice is not None and d.spice_level > max_spice:
            continue
        if max_price is not None and d.price > max_price:
            continue
        if max_budget is not None and not is_within_budget(d.price + delivery_fee, max_budget, strict=budget_strict):
            continue
        eta_bd = compute_eta_breakdown(d.prep_minutes, dist_km)
        if max_eta is not None and eta_bd["eta_minutes"] > max_eta:
            continue
        if query and query.strip().lower() not in d.name.lower():
            continue

        dishes_out.append(
            _dish_to_out(
                d,
                r,
                effective_diet=effective_diet,
                effective_allergens=user_allergens,
                dist_km=dist_km,
                delivery_fee=delivery_fee,
                has_explicit_addr=has_explicit_addr,
                request_budget=max_budget,
                default_budget=default_budget,
                budget_strict=budget_strict,
                max_eta=max_eta,
                is_safe=is_safe,
                warnings=warnings,
            )
        )

    # Consistent restaurant ETA anchored to fastest matching dish (or fastest store dish if 0 matched)
    rest_prep = (
        min(d.prep_minutes for d in dishes_out)
        if dishes_out
        else min((d.prep_minutes for d in r.dishes), default=15)
    )
    rest_out = _restaurant_to_out(r, user, prep_minutes=rest_prep, matching_dish_count=len(dishes_out))
    return MenuOut(restaurant=rest_out, dishes=dishes_out, filtered_unsafe_count=filtered_unsafe)


def _get_or_create_cart(db: Session, user_id: uuid.UUID, *, lock: bool = False) -> Cart:
    stmt = (
        select(Cart)
        .options(selectinload(Cart.items).selectinload(CartItem.dish))
        .where(Cart.user_id == user_id)
        .execution_options(populate_existing=True)
    )
    if lock and db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    cart = db.scalar(stmt)
    if cart is None:
        cart = Cart(user_id=user_id, version=1)
        db.add(cart)
        db.flush()
    return cart


def _build_cart_out(
    db: Session,
    user: User,
    cart: Cart,
    *,
    address_id: uuid.UUID | None = None,
    max_budget: int | None = None,
    budget_strict: bool = False,
    max_eta: int | None = None,
    allow_over_default_budget: bool = False,
) -> CartOut:
    items_out: list[CartItemOut] = []
    subtotal = 0
    max_prep = 0
    rest_name: str | None = None
    delivery_fee = 0
    dist_km: float | None = None
    eta_bd: dict[str, int] | None = None
    has_explicit_addr = False
    restaurant: Restaurant | None = None
    dishes: list[Dish] = []

    if cart.restaurant_id and cart.items:
        restaurant = db.get(Restaurant, cart.restaurant_id)
        if restaurant:
            rest_name = restaurant.name
            addr = _get_user_delivery_address(user, restaurant.city, address_id=address_id)
            has_explicit_addr = addr.get("label") != "City Center"
            dist_km = compute_road_distance_km(restaurant.lat, restaurant.lng, addr["lat"], addr["lng"])
            delivery_fee = compute_delivery_fee(dist_km)
        else:
            dist_km = None
            delivery_fee = 0

        for item in cart.items:
            dish = item.dish
            dishes.append(dish)
            line_total = dish.price * item.quantity
            subtotal += line_total
            max_prep = max(max_prep, dish.prep_minutes)
            items_out.append(
                CartItemOut(
                    id=item.id,
                    dish_id=dish.id,
                    dish_name=dish.name,
                    veg_type=dish.veg_type,
                    jain_friendly=dish.jain_friendly,
                    spice_level=dish.spice_level,
                    allergens=dish.allergens,
                    prep_minutes=dish.prep_minutes,
                    quantity=item.quantity,
                    unit_price=dish.price,
                    line_total=line_total,
                )
            )
        if dist_km is not None:
            eta_bd = compute_eta_breakdown(max_prep, dist_km)

    total_amount = subtotal + delivery_fee if items_out else 0
    default_budget = user.profile.default_budget if user.profile else None
    effective_budget = max_budget if max_budget is not None else default_budget
    exceeds_default = bool(default_budget is not None and total_amount > default_budget)
    eta_source = "address" if has_explicit_addr else "city_center"

    cart_trust: DishTrustReportOut | None = None
    if items_out:
        trust_dict = build_order_trust_report(
            user_diet=user.profile.diet,
            user_allergens=user.profile.allergens or [],
            dishes=dishes,
            restaurant=restaurant,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            eta_minutes=eta_bd["eta_minutes"] if eta_bd else None,
            has_explicit_address=has_explicit_addr,
            request_budget=max_budget,
            default_budget=default_budget,
            allow_over_default_budget=allow_over_default_budget,
            budget_strict=budget_strict,
            max_eta=max_eta,
            prep_minutes=eta_bd["prep_minutes"] if eta_bd else None,
            travel_minutes=eta_bd["travel_minutes"] if eta_bd else None,
            dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"] if eta_bd else None,
            eta_source=eta_source,
        )
        cart_trust = DishTrustReportOut.model_validate(trust_dict)

    return CartOut(
        cart_id=cart.id,
        restaurant_id=cart.restaurant_id if items_out else None,
        restaurant_name=rest_name,
        version=cart.version,
        items=items_out,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        taxes=0,
        other_charges=0,
        total_amount=total_amount,
        eta_minutes=eta_bd["eta_minutes"] if eta_bd else None,
        prep_minutes=eta_bd["prep_minutes"] if eta_bd else None,
        travel_minutes=eta_bd["travel_minutes"] if eta_bd else None,
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"] if eta_bd else None,
        distance_km=dist_km,
        eta_source=eta_source,
        request_budget=max_budget,
        default_budget=default_budget,
        effective_budget=effective_budget,
        budget_strict=budget_strict,
        exceeds_default_budget=exceeds_default,
        trust=cart_trust,
    )


def view_cart(
    db: Session,
    user: User,
    *,
    address_id: uuid.UUID | None = None,
    max_budget: int | None = None,
    budget_strict: bool = False,
    max_eta: int | None = None,
    allow_over_default_budget: bool = False,
) -> CartOut:
    """Return the authenticated user's cart with authoritative pricing, ETA, and Trust Layer."""
    cart = _get_or_create_cart(db, user.id)
    return _build_cart_out(
        db,
        user,
        cart,
        address_id=address_id,
        max_budget=max_budget,
        budget_strict=budget_strict,
        max_eta=max_eta,
    )


def add_to_cart(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int = 1,
    max_budget: int | None = None,
    budget_strict: bool = False,
    ignore_default_budget: bool = False,
) -> CartOut:
    """Validate open restaurant, diet, fail-closed allergens, and budget before adding to cart."""
    if quantity <= 0:
        raise DomainPolicyError("INVALID_QUANTITY", "Quantity must be at least 1.", status_code=400)

    dish = db.scalar(select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == dish_id))
    if not dish:
        raise DomainPolicyError("DISH_NOT_FOUND", f"Dish '{dish_id}' does not exist.", status_code=404)

    restaurant = dish.restaurant
    check_restaurant_open(restaurant)
    enforce_dish_safety(user.profile.diet, user.profile.allergens or [], dish)

    cart = _get_or_create_cart(db, user.id, lock=True)
    if cart.items and cart.restaurant_id and cart.restaurant_id != restaurant.id:
        raise DomainPolicyError(
            "DIFFERENT_RESTAURANT_IN_CART",
            f"Your cart currently has items from restaurant '{cart.restaurant_id}'. Clear your cart before adding from '{restaurant.id}'.",
            status_code=409,
            details={"current_restaurant_id": cart.restaurant_id, "requested_restaurant_id": restaurant.id},
        )

    addr = _get_user_delivery_address(user, restaurant.city)
    dist_km = compute_road_distance_km(restaurant.lat, restaurant.lng, addr["lat"], addr["lng"])
    delivery_fee = compute_delivery_fee(dist_km)

    projected_subtotal = dish.price * quantity
    existing_item: CartItem | None = None
    for it in cart.items:
        if it.dish_id == dish.id:
            existing_item = it
        projected_subtotal += it.dish.price * it.quantity

    effective_budget = max_budget if max_budget is not None else (
        None if ignore_default_budget else user.profile.default_budget
    )
    enforce_budget(projected_subtotal + delivery_fee, effective_budget, strict=budget_strict)

    cart.restaurant_id = restaurant.id
    if existing_item:
        if existing_item.quantity + quantity > 50:
            raise DomainPolicyError(
                "INVALID_QUANTITY",
                "Maximum quantity per dish in cart is 50.",
                status_code=400,
                details={"dish_id": dish.id, "current_quantity": existing_item.quantity, "max_quantity": 50},
            )
        existing_item.quantity += quantity
        existing_item.unit_price_snapshot = dish.price
    else:
        db.add(
            CartItem(
                cart_id=cart.id,
                dish_id=dish.id,
                quantity=quantity,
                unit_price_snapshot=dish.price,
            )
        )
    cart.version += 1
    _clear_pending_confirmations(db, user.id)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainPolicyError(
            "CART_CONFLICT",
            "Cart was updated concurrently. Please retry.",
            status_code=409,
        ) from exc

    refreshed = _get_or_create_cart(db, user.id)
    return _build_cart_out(db, user, refreshed, max_budget=max_budget, budget_strict=budget_strict)


def update_cart_item(
    db: Session,
    user: User,
    *,
    dish_id: str,
    quantity: int,
    max_budget: int | None = None,
    budget_strict: bool = False,
    ignore_default_budget: bool = False,
) -> CartOut:
    """Update quantity of a dish in user's cart (0 removes it)."""
    cart = _get_or_create_cart(db, user.id, lock=True)
    target = next((it for it in cart.items if it.dish_id == dish_id), None)
    if not target:
        raise DomainPolicyError("CART_ITEM_NOT_FOUND", f"Dish '{dish_id}' is not in your cart.", status_code=404)

    if quantity <= 0:
        db.delete(target)
        remaining = [it for it in cart.items if it.id != target.id]
        if not remaining:
            cart.restaurant_id = None
        cart.version += 1
        _clear_pending_confirmations(db, user.id)
        db.commit()
        return _build_cart_out(db, user, _get_or_create_cart(db, user.id))

    restaurant = db.get(Restaurant, cart.restaurant_id) if cart.restaurant_id else None
    if restaurant:
        check_restaurant_open(restaurant)
        addr = _get_user_delivery_address(user, restaurant.city)
        dist_km = compute_road_distance_km(restaurant.lat, restaurant.lng, addr["lat"], addr["lng"])
        delivery_fee = compute_delivery_fee(dist_km)
    else:
        delivery_fee = 0

    projected_subtotal = sum(
        (target.dish.price * quantity) if it.id == target.id else (it.dish.price * it.quantity)
        for it in cart.items
    )
    effective_budget = max_budget if max_budget is not None else (
        None if ignore_default_budget else user.profile.default_budget
    )
    enforce_budget(projected_subtotal + delivery_fee, effective_budget, strict=budget_strict)

    target.quantity = quantity
    cart.version += 1
    _clear_pending_confirmations(db, user.id)
    try:
        db.commit()
    except IntegrityError as exc:
        db.rollback()
        raise DomainPolicyError("CART_CONFLICT", "Cart was updated concurrently. Please retry.", status_code=409) from exc
    return _build_cart_out(db, user, _get_or_create_cart(db, user.id), max_budget=max_budget, budget_strict=budget_strict)


def remove_cart_item(db: Session, user: User, *, dish_id: str) -> CartOut:
    """Remove a dish from user's cart."""
    return update_cart_item(db, user, dish_id=dish_id, quantity=0)


def clear_cart(db: Session, user: User) -> CartOut:
    """Empty the user's cart and bump cart version to invalidate prior confirmations."""
    cart = _get_or_create_cart(db, user.id, lock=True)
    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.version += 1
    _clear_pending_confirmations(db, user.id)
    db.commit()
    return _build_cart_out(db, user, _get_or_create_cart(db, user.id))


def build_preview_out_from_confirmation(
    db: Session,
    user: User,
    conf: OrderConfirmation,
) -> OrderPreviewOut | None:
    """Hydrate a live OrderPreviewOut (including Trust Layer, ETA breakdown, and address) from DB confirmation."""
    if conf.user_id != user.id or conf.used_at is not None or conf.address_invalidated:
        return None
    if _as_utc(conf.expires_at) <= datetime.now(timezone.utc):
        return None
    cart = _get_or_create_cart(db, user.id)
    if not cart.items or cart.id != conf.cart_id or cart.version != conf.cart_version:
        return None
    if cart.restaurant_id != conf.restaurant_id:
        return None

    restaurant = db.get(Restaurant, conf.restaurant_id)
    if not restaurant:
        return None
    try:
        addr_snapshot = _get_user_delivery_address(user, restaurant.city, address_id=conf.address_id)
    except DomainPolicyError:
        return None

    has_explicit_addr = addr_snapshot.get("label") != "City Center"
    dist_km = compute_road_distance_km(restaurant.lat, restaurant.lng, addr_snapshot["lat"], addr_snapshot["lng"])
    delivery_fee = compute_delivery_fee(dist_km)
    max_prep = max(item.dish.prep_minutes for item in cart.items)
    eta_bd = compute_eta_breakdown(max_prep, dist_km)
    eta_source = "address" if has_explicit_addr else "city_center"
    cart_out = _build_cart_out(
        db,
        user,
        cart,
        address_id=conf.address_id,
        max_budget=conf.max_budget,
        budget_strict=conf.budget_strict,
        max_eta=conf.max_eta,
        allow_over_default_budget=conf.allow_over_default_budget,
    )
    total_amount = cart_out.subtotal + delivery_fee
    trust_report = cart_out.trust
    can_confirm = bool(trust_report and trust_report.overall_status == "PASS")
    return OrderPreviewOut(
        confirmation_id=conf.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        cart_version=cart.version,
        items=cart_out.items,
        subtotal=cart_out.subtotal,
        delivery_fee=delivery_fee,
        taxes=0,
        other_charges=0,
        total_amount=total_amount,
        eta_minutes=eta_bd["eta_minutes"],
        prep_minutes=eta_bd["prep_minutes"],
        travel_minutes=eta_bd["travel_minutes"],
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"],
        distance_km=dist_km,
        eta_source=eta_source,
        request_budget=conf.max_budget,
        default_budget=user.profile.default_budget,
        effective_budget=trust_report.effective_budget if trust_report else None,
        budget_strict=conf.budget_strict,
        max_eta=conf.max_eta,
        can_confirm=can_confirm,
        trust=trust_report,
        requires_high_value_confirm=total_amount > HIGH_VALUE_THRESHOLD_INR,
        exceeds_default_budget=bool(user.profile.default_budget is not None and total_amount > user.profile.default_budget),
        delivery_address=addr_snapshot,
        expires_at=_as_utc(conf.expires_at),
    )


def preview_order(
    db: Session,
    user: User,
    *,
    max_budget: int | None = None,
    budget_strict: bool = False,
    max_eta: int | None = None,
    allow_over_default_budget: bool = False,
    address_id: uuid.UUID | None = None,
) -> OrderPreviewOut:
    """Revalidate all 6 mandatory Trust Layer checks and mint a single-use, time-bound confirmation_id."""
    cart = _get_or_create_cart(db, user.id)
    if not cart.items or not cart.restaurant_id:
        raise DomainPolicyError("EMPTY_CART", "Cannot preview order because your cart is empty.", status_code=400)

    restaurant = db.get(Restaurant, cart.restaurant_id)
    if not restaurant:
        raise DomainPolicyError("RESTAURANT_NOT_FOUND", "Cart restaurant no longer exists.", status_code=404)

    addr_snapshot = _get_user_delivery_address(user, restaurant.city, address_id=address_id)
    if address_id is not None and addr_snapshot["city"].strip().lower() != restaurant.city.strip().lower():
        raise DomainPolicyError(
            "CROSS_CITY_DELIVERY",
            f"Selected address is in {addr_snapshot['city']}, but '{restaurant.name}' only delivers in {restaurant.city}.",
            status_code=422,
            details={"address_city": addr_snapshot["city"], "restaurant_city": restaurant.city},
        )
    has_explicit_addr = addr_snapshot.get("label") != "City Center"
    dist_km = compute_road_distance_km(restaurant.lat, restaurant.lng, addr_snapshot["lat"], addr_snapshot["lng"])
    delivery_fee = compute_delivery_fee(dist_km)
    eta_source = "address" if has_explicit_addr else "city_center"

    cart_out = _build_cart_out(
        db,
        user,
        cart,
        address_id=address_id,
        max_budget=max_budget,
        budget_strict=budget_strict,
        max_eta=max_eta,
        allow_over_default_budget=allow_over_default_budget,
    )
    subtotal = cart_out.subtotal
    total_amount = subtotal + delivery_fee
    max_prep = max(item.dish.prep_minutes for item in cart.items)
    eta_bd = compute_eta_breakdown(max_prep, dist_km)

    # Strict 6-check Trust Layer gate: FAIL or UNKNOWN blocks preview confirmation creation!
    trust_report = cart_out.trust
    trust_dict = trust_report.model_dump() if trust_report is not None else build_order_trust_report(
        user_diet=user.profile.diet,
        user_allergens=user.profile.allergens or [],
        dishes=[item.dish for item in cart.items],
        restaurant=restaurant,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        eta_minutes=eta_bd["eta_minutes"],
        has_explicit_address=has_explicit_addr,
        request_budget=max_budget,
        default_budget=user.profile.default_budget,
        allow_over_default_budget=allow_over_default_budget,
        budget_strict=budget_strict,
        max_eta=max_eta,
        prep_minutes=eta_bd["prep_minutes"],
        travel_minutes=eta_bd["travel_minutes"],
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"],
        eta_source=eta_source,
    )
    enforce_trust_report_pass(trust_dict)

    exceeds_default = bool(user.profile.default_budget is not None and total_amount > user.profile.default_budget)
    now = datetime.now(timezone.utc)
    expires_at = now + timedelta(minutes=CONFIRMATION_TTL_MINUTES)
    requires_high_value = total_amount > HIGH_VALUE_THRESHOLD_INR

    selected_addr_uuid = address_id if address_id is not None else None
    confirmation = OrderConfirmation(
        user_id=user.id,
        cart_id=cart.id,
        address_id=selected_addr_uuid,
        restaurant_id=restaurant.id,
        cart_version=cart.version,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        total_amount=total_amount,
        eta_minutes=eta_bd["eta_minutes"],
        max_budget=max_budget,
        budget_strict=bool(budget_strict),
        max_eta=max_eta,
        allow_over_default_budget=bool(allow_over_default_budget),
        items_snapshot=_build_items_snapshot(cart),
        requires_high_value_confirm=requires_high_value,
        expires_at=expires_at,
    )
    db.add(confirmation)
    db.commit()
    db.refresh(confirmation)

    return OrderPreviewOut(
        confirmation_id=confirmation.id,
        restaurant_id=restaurant.id,
        restaurant_name=restaurant.name,
        cart_version=cart.version,
        items=cart_out.items,
        subtotal=subtotal,
        delivery_fee=delivery_fee,
        taxes=0,
        other_charges=0,
        total_amount=total_amount,
        eta_minutes=eta_bd["eta_minutes"],
        prep_minutes=eta_bd["prep_minutes"],
        travel_minutes=eta_bd["travel_minutes"],
        dispatch_buffer_minutes=eta_bd["dispatch_buffer_minutes"],
        distance_km=dist_km,
        eta_source=eta_source,
        request_budget=max_budget,
        default_budget=user.profile.default_budget,
        effective_budget=trust_dict["effective_budget"],
        budget_strict=bool(budget_strict),
        max_eta=max_eta,
        can_confirm=True,
        trust=DishTrustReportOut.model_validate(trust_dict),
        requires_high_value_confirm=requires_high_value,
        exceeds_default_budget=exceeds_default,
        delivery_address=addr_snapshot,
        expires_at=_as_utc(confirmation.expires_at),
    )


def place_order(
    db: Session,
    user: User,
    *,
    confirmation_id: uuid.UUID,
    high_value_confirmed: bool = False,
) -> OrderOut:
    """Atomically verify confirmation_id, revalidate all 6 Trust Layer checks, and place order."""
    now = datetime.now(timezone.utc)

    stmt = select(OrderConfirmation).where(OrderConfirmation.id == confirmation_id)
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()

    conf = db.scalar(stmt)
    if not conf or conf.user_id != user.id:
        raise DomainPolicyError(
            "INVALID_CONFIRMATION",
            "Confirmation ID is invalid or does not belong to the authenticated user.",
            status_code=404,
        )
    if conf.used_at is not None:
        raise DomainPolicyError(
            "CONFIRMATION_ALREADY_USED",
            "This confirmation ID has already been used to place an order.",
            status_code=409,
        )
    if _as_utc(conf.expires_at) <= now:
        raise DomainPolicyError(
            "CONFIRMATION_EXPIRED",
            "Confirmation ID has expired. Please preview the order again.",
            status_code=409,
        )
    if conf.address_invalidated:
        raise DomainPolicyError(
            "ADDRESS_CHANGED",
            "The delivery address selected for this preview was deleted. Please preview the order again.",
            status_code=409,
        )

    cart = _get_or_create_cart(db, user.id)
    if not cart.items or cart.id != conf.cart_id or cart.version != conf.cart_version:
        raise DomainPolicyError(
            "STALE_CONFIRMATION",
            "Cart was modified after preview. Please run preview_order again.",
            status_code=409,
        )
    if cart.restaurant_id != conf.restaurant_id:
        raise DomainPolicyError(
            "CART_MISMATCH",
            "Cart restaurant does not match the preview confirmation. Please preview the order again.",
            status_code=409,
        )

    # Verify exact dish IDs & quantities against snapshot (protects even against out-of-band DB edits)
    if conf.items_snapshot is not None:
        snap_pairs = sorted((x["dish_id"], int(x["quantity"])) for x in conf.items_snapshot)
        live_pairs = sorted((it.dish_id, int(it.quantity)) for it in cart.items)
        if snap_pairs != live_pairs:
            raise DomainPolicyError(
                "CART_MISMATCH",
                "Cart dish IDs or quantities no longer match the preview confirmation. Please preview again.",
                status_code=409,
            )

    enforce_high_value_guard(conf.total_amount, high_value_confirmed)

    restaurant = db.get(Restaurant, conf.restaurant_id)
    if not restaurant:
        raise DomainPolicyError("RESTAURANT_NOT_FOUND", "Restaurant no longer exists.", status_code=404)
    check_restaurant_open(restaurant)

    for item in cart.items:
        enforce_dish_safety(user.profile.diet, user.profile.allergens or [], item.dish)

    # Recompute live subtotal, delivery fee & ETA to detect drift between preview and placement
    live_subtotal = sum(item.dish.price * item.quantity for item in cart.items)
    if conf.address_id is not None:
        try:
            addr_snapshot = _get_user_delivery_address(user, restaurant.city, address_id=conf.address_id)
        except DomainPolicyError as exc:
            raise DomainPolicyError(
                "ADDRESS_CHANGED",
                "The delivery address selected for this preview is no longer available. Please preview the order again.",
                status_code=409,
            ) from exc
        if addr_snapshot["city"].strip().lower() != restaurant.city.strip().lower():
            raise DomainPolicyError(
                "CROSS_CITY_DELIVERY",
                f"Selected address is in {addr_snapshot['city']}, but '{restaurant.name}' only delivers in {restaurant.city}.",
                status_code=422,
                details={"address_city": addr_snapshot["city"], "restaurant_city": restaurant.city},
            )
    else:
        addr_snapshot = _get_user_delivery_address(user, restaurant.city)

    has_explicit_addr = addr_snapshot.get("label") != "City Center"
    live_dist_km = compute_road_distance_km(restaurant.lat, restaurant.lng, addr_snapshot["lat"], addr_snapshot["lng"])
    live_delivery_fee = compute_delivery_fee(live_dist_km)
    if live_subtotal != conf.subtotal or live_delivery_fee != conf.delivery_fee:
        raise DomainPolicyError(
            "PRICE_CHANGED",
            f"Order total changed since preview (was ₹{conf.total_amount}, now ₹{live_subtotal + live_delivery_fee}). Please preview the order again.",
            status_code=409,
            details={
                "preview_subtotal": conf.subtotal,
                "live_subtotal": live_subtotal,
                "preview_delivery_fee": conf.delivery_fee,
                "live_delivery_fee": live_delivery_fee,
            },
        )

    max_prep = max(item.dish.prep_minutes for item in cart.items)
    live_eta_bd = compute_eta_breakdown(max_prep, live_dist_km)
    live_trust = build_order_trust_report(
        user_diet=user.profile.diet,
        user_allergens=user.profile.allergens or [],
        dishes=[item.dish for item in cart.items],
        restaurant=restaurant,
        subtotal=live_subtotal,
        delivery_fee=live_delivery_fee,
        eta_minutes=live_eta_bd["eta_minutes"],
        has_explicit_address=has_explicit_addr,
        request_budget=conf.max_budget,
        default_budget=user.profile.default_budget,
        allow_over_default_budget=conf.allow_over_default_budget,
        budget_strict=conf.budget_strict,
        max_eta=conf.max_eta,
        prep_minutes=live_eta_bd["prep_minutes"],
        travel_minutes=live_eta_bd["travel_minutes"],
        dispatch_buffer_minutes=live_eta_bd["dispatch_buffer_minutes"],
        eta_source="address" if has_explicit_addr else "city_center",
    )
    enforce_trust_report_pass(live_trust)

    # Atomic single-use claim preventing concurrent double-placement & mid-transaction expiry
    claim = db.execute(
        update(OrderConfirmation)
        .where(
            OrderConfirmation.id == confirmation_id,
            OrderConfirmation.user_id == user.id,
            OrderConfirmation.used_at.is_(None),
            OrderConfirmation.address_invalidated.is_(False),
            OrderConfirmation.expires_at > now,
        )
        .values(used_at=now)
        .execution_options(synchronize_session=False)
    )
    if claim.rowcount != 1:
        db.rollback()
        raise DomainPolicyError(
            "CONFIRMATION_ALREADY_USED",
            "Confirmation ID was already consumed or expired.",
            status_code=409,
        )

    order = Order(
        user_id=user.id,
        restaurant_id=restaurant.id,
        confirmation_id=conf.id,
        status="PLACED",
        subtotal=live_subtotal,
        delivery_fee=live_delivery_fee,
        total_amount=live_subtotal + live_delivery_fee,
        eta_minutes=live_eta_bd["eta_minutes"],
        delivery_address_snapshot=addr_snapshot,
    )
    db.add(order)
    db.flush()

    for item in cart.items:
        db.add(
            OrderItem(
                order_id=order.id,
                dish_id=item.dish_id,
                dish_name_snapshot=item.dish.name,
                quantity=item.quantity,
                unit_price=item.dish.price,
            )
        )
    db.add(
        OrderStatusEvent(
            order_id=order.id,
            status="PLACED",
            note=f"Order placed with {restaurant.name}.",
        )
    )

    db.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
    cart.restaurant_id = None
    cart.version += 1
    _clear_pending_confirmations(db, user.id)
    db.commit()

    return track_order(db, user, order.id)


def _order_to_out(order: Order) -> OrderOut:
    return OrderOut(
        id=order.id,
        restaurant_id=order.restaurant_id,
        restaurant_name=order.restaurant.name if order.restaurant else order.restaurant_id,
        status=order.status,
        subtotal=order.subtotal,
        delivery_fee=order.delivery_fee,
        taxes=0,
        other_charges=0,
        total_amount=order.total_amount,
        eta_minutes=order.eta_minutes,
        delivery_address=order.delivery_address_snapshot,
        items=[
            OrderItemOut(
                dish_id=it.dish_id,
                dish_name=it.dish_name_snapshot,
                quantity=it.quantity,
                unit_price=it.unit_price,
                line_total=it.unit_price * it.quantity,
            )
            for it in order.items
        ],
        events=[
            OrderStatusEventOut(
                status=ev.status,
                note=ev.note,
                created_at=_as_utc(ev.created_at),
            )
            for ev in order.events
        ],
        created_at=_as_utc(order.created_at),
        updated_at=_as_utc(order.updated_at),
    )


def list_orders(db: Session, user: User) -> list[OrderOut]:
    """List orders belonging exclusively to the authenticated user."""
    orders = db.scalars(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events), selectinload(Order.restaurant))
        .where(Order.user_id == user.id)
        .order_by(Order.created_at.desc())
        .execution_options(populate_existing=True)
    ).all()
    return [_order_to_out(o) for o in orders]


def track_order(db: Session, user: User, order_id: uuid.UUID) -> OrderOut:
    """Return status and event history for an order owned by the authenticated user."""
    order = db.scalar(
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user.id)
        .execution_options(populate_existing=True)
    )
    if not order:
        raise DomainPolicyError("ORDER_NOT_FOUND", "Order not found.", status_code=404)
    return _order_to_out(order)


def cancel_order(db: Session, user: User, order_id: uuid.UUID, reason: str = "Cancelled by user") -> OrderOut:
    """Cancel an order owned by the authenticated user if still in a cancellable stage."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if not order:
        raise DomainPolicyError("ORDER_NOT_FOUND", "Order not found.", status_code=404)

    if order.status not in CANCELLABLE_STATUSES:
        raise DomainPolicyError(
            "ORDER_NOT_CANCELLABLE",
            f"Order cannot be cancelled once it is in '{order.status}' state.",
            status_code=409,
            details={"current_status": order.status},
        )

    order.status = "CANCELLED"
    db.add(OrderStatusEvent(order_id=order.id, status="CANCELLED", note=reason))
    db.commit()
    return track_order(db, user, order.id)


def advance_order_status(db: Session, user: User, order_id: uuid.UUID) -> OrderOut:
    """Controlled lifecycle simulator stepping PLACED -> ACCEPTED -> PREPARING -> OUT_FOR_DELIVERY -> DELIVERED."""
    stmt = (
        select(Order)
        .options(selectinload(Order.items), selectinload(Order.events), selectinload(Order.restaurant))
        .where(Order.id == order_id, Order.user_id == user.id)
    )
    if db.bind is not None and db.bind.dialect.name == "postgresql":
        stmt = stmt.with_for_update()
    order = db.scalar(stmt)
    if not order:
        raise DomainPolicyError("ORDER_NOT_FOUND", "Order not found.", status_code=404)

    next_status = VALID_TRANSITIONS.get(order.status)
    if not next_status:
        raise DomainPolicyError(
            "INVALID_STATE_TRANSITION",
            f"Order in '{order.status}' state cannot advance further.",
            status_code=409,
            details={"current_status": order.status},
        )

    notes = {
        "ACCEPTED": "Restaurant accepted your order.",
        "PREPARING": "Kitchen is preparing your dishes.",
        "OUT_FOR_DELIVERY": "Delivery partner picked up your order.",
        "DELIVERED": "Order delivered. Enjoy your meal!",
    }
    order.status = next_status
    db.add(OrderStatusEvent(order_id=order.id, status=next_status, note=notes[next_status]))
    db.commit()
    return track_order(db, user, order.id)
