"""Deterministic Policy Engine enforcing diet, allergen, budget, ETA, and Trust Layer rules."""

from typing import Any

from app.models.catalog import Dish, Restaurant
from app.services.allergens import normalize_allergen, normalize_allergens, normalize_diet

HIGH_VALUE_THRESHOLD_INR = 2000
MANDATORY_TRUST_KEYS = (
    "dietary",
    "allergen",
    "budget",
    "availability",
    "dish_availability",
    "eta",
)


class DomainPolicyError(Exception):
    """Structured error raised whenever a business or security invariant is violated."""

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int = 400,
        details: dict[str, Any] | None = None,
    ):
        self.code = code
        self.message = message
        self.status_code = status_code
        self.details = details or {}
        super().__init__(message)


def check_restaurant_open(restaurant: Restaurant) -> None:
    """Block ordering or cart modifications for closed restaurants."""
    if not restaurant.is_open:
        raise DomainPolicyError(
            "RESTAURANT_CLOSED",
            f"'{restaurant.name}' ({restaurant.id}) is currently closed and cannot accept orders.",
            status_code=409,
            details={"restaurant_id": restaurant.id, "open_hours": restaurant.open_hours},
        )


def is_dish_diet_compatible(user_diet: str, dish: Dish) -> tuple[bool, str | None]:
    """Evaluate structured dietary rules strictly from database fields (never dish names)."""
    diet = normalize_diet(user_diet)
    if diet == "veg":
        if dish.veg_type != "veg":
            return False, f"Dish '{dish.name}' ({dish.veg_type}) is not compatible with vegetarian diet."
        return True, None
    if diet == "jain":
        if dish.veg_type != "veg" or not dish.jain_friendly:
            return False, f"Dish '{dish.name}' is not marked Jain-friendly."
        return True, None
    if diet == "eggetarian":
        if dish.veg_type not in ("veg", "egg"):
            return False, f"Dish '{dish.name}' ({dish.veg_type}) is not compatible with eggetarian diet."
        return True, None
    # nonveg
    return True, None


def is_dish_allergen_safe(user_allergens: list[str], dish: Dish) -> tuple[bool, str | None]:
    """Fail-closed allergen validation: reject missing/unverified allergen metadata or conflicts."""
    restricted = set(normalize_allergens(user_allergens))
    if not restricted:
        if not dish.allergen_info_verified or dish.allergens is None:
            return True, "Allergen metadata unverified"
        return True, None

    if not dish.allergen_info_verified or dish.allergens is None:
        return (
            False,
            f"Allergen information for '{dish.name}' is missing or unverified; rejected for safety (fail-closed).",
        )

    dish_allergens = {normalize_allergen(a) for a in dish.allergens}
    overlap = sorted(restricted & dish_allergens)
    if overlap:
        return (
            False,
            f"Dish '{dish.name}' contains restricted allergen(s): {', '.join(overlap)}.",
        )
    return True, None


def evaluate_dish_policy(
    *,
    user_diet: str,
    user_allergens: list[str],
    dish: Dish,
) -> tuple[bool, list[str]]:
    """Return (is_safe, list_of_reasons) for a dish against user constraints."""
    reasons: list[str] = []
    diet_ok, diet_reason = is_dish_diet_compatible(user_diet, dish)
    if not diet_ok and diet_reason:
        reasons.append(diet_reason)

    allergen_ok, allergen_reason = is_dish_allergen_safe(user_allergens, dish)
    if not allergen_ok and allergen_reason:
        reasons.append(allergen_reason)

    return len(reasons) == 0, reasons


def enforce_dish_safety(user_diet: str, user_allergens: list[str], dish: Dish) -> None:
    """Raise DomainPolicyError if dish violates user diet or allergen constraints."""
    diet_ok, diet_reason = is_dish_diet_compatible(user_diet, dish)
    if not diet_ok:
        raise DomainPolicyError(
            "DIET_VIOLATION",
            diet_reason or "Dietary preference violation.",
            status_code=422,
            details={
                "dish_id": dish.id,
                "user_diet": user_diet,
                "dish_veg_type": dish.veg_type,
                "jain_friendly": dish.jain_friendly,
            },
        )

    allergen_ok, allergen_reason = is_dish_allergen_safe(user_allergens, dish)
    if not allergen_ok:
        code = (
            "ALLERGEN_DATA_MISSING"
            if (not dish.allergen_info_verified or dish.allergens is None)
            else "ALLERGEN_CONFLICT"
        )
        raise DomainPolicyError(
            code,
            allergen_reason or "Allergen safety violation.",
            status_code=422,
            details={
                "dish_id": dish.id,
                "dish_allergens": dish.allergens,
                "user_allergens": user_allergens,
            },
        )


def is_within_budget(total_amount: int, budget_limit: int | None, *, strict: bool = False) -> bool:
    """Return True if total_amount satisfies budget_limit (strict '<' for 'under', '<=' otherwise)."""
    if budget_limit is None:
        return True
    return total_amount < budget_limit if strict else total_amount <= budget_limit


def enforce_budget(total_amount: int, budget_limit: int | None, *, strict: bool = False) -> None:
    """Reject totals violating the active budget limit."""
    if budget_limit is not None and not is_within_budget(total_amount, budget_limit, strict=strict):
        op_word = "must be strictly under" if strict else "exceeds budget limit of"
        msg = (
            f"Total ₹{total_amount} (including delivery) {op_word} ₹{budget_limit}."
            if strict
            else f"Total ₹{total_amount} (including delivery) exceeds budget limit of ₹{budget_limit}."
        )
        raise DomainPolicyError(
            "BUDGET_EXCEEDED",
            msg,
            status_code=422,
            details={"total_amount": total_amount, "budget_limit": budget_limit, "strict": strict},
        )


def enforce_high_value_guard(total_amount: int, high_value_confirmed: bool) -> None:
    """Require explicit additional confirmation for orders above ₹2,000."""
    if total_amount > HIGH_VALUE_THRESHOLD_INR and not high_value_confirmed:
        raise DomainPolicyError(
            "HIGH_VALUE_CONFIRMATION_REQUIRED",
            f"Order total ₹{total_amount} exceeds ₹{HIGH_VALUE_THRESHOLD_INR} and requires explicit high-value confirmation.",
            status_code=409,
            details={"total_amount": total_amount, "threshold": HIGH_VALUE_THRESHOLD_INR},
        )


def _compute_budget_check(
    *,
    subtotal: int,
    delivery_fee: int,
    taxes: int,
    other_charges: int,
    request_budget: int | None,
    default_budget: int | None,
    budget_strict: bool,
    budget_source: str | None = None,
) -> tuple[str, str, int | None, str, int]:
    total = int(subtotal) + int(delivery_fee) + int(taxes) + int(other_charges)
    if request_budget is not None:
        effective_budget = int(request_budget)
        source = budget_source or "request"
    elif default_budget is not None:
        effective_budget = int(default_budget)
        source = budget_source or "profile"
    else:
        effective_budget = None
        source = "none"

    fee_note = f"₹{subtotal} + ₹{delivery_fee} delivery"
    if taxes:
        fee_note += f" + ₹{taxes} tax"
    if other_charges:
        fee_note += f" + ₹{other_charges} charges"

    if effective_budget is None:
        return (
            "UNKNOWN",
            f"₹{total} ({fee_note}) — no active budget set (set a profile or request budget to confirm).",
            None,
            source,
            total,
        )

    source_lbl = "request budget" if source == "request" else "profile budget"
    op_sym = "<" if budget_strict else "≤"
    if is_within_budget(total, effective_budget, strict=budget_strict):
        return (
            "PASS",
            f"₹{total} ({fee_note}) fits {source_lbl} ({op_sym} ₹{effective_budget}).",
            effective_budget,
            source,
            total,
        )
    verb = "is not strictly under" if budget_strict else "exceeds"
    return (
        "FAIL",
        f"₹{total} ({fee_note}) {verb} {source_lbl} of ₹{effective_budget}.",
        effective_budget,
        source,
        total,
    )


def _compute_eta_check(
    *,
    eta_minutes: int | None,
    prep_minutes: int | None,
    travel_minutes: int | None,
    dispatch_buffer_minutes: int | None,
    has_explicit_address: bool,
    max_eta: int | None,
) -> tuple[str, str]:
    if eta_minutes is None or eta_minutes <= 0:
        return "UNKNOWN", "Delivery time unavailable."
    if not has_explicit_address:
        return (
            "UNKNOWN",
            f"Est. {eta_minutes} min from city center (add a saved address in this city for verified ETA).",
        )
    parts: list[str] = []
    if prep_minutes is not None:
        parts.append(f"{prep_minutes} min prep")
    if travel_minutes is not None:
        parts.append(f"{travel_minutes} min travel")
    if dispatch_buffer_minutes is not None:
        parts.append(f"{dispatch_buffer_minutes} min buffer")
    breakdown = f" ({' + '.join(parts)})" if parts else ""
    if max_eta is not None and eta_minutes > max_eta:
        return "FAIL", f"Est. {eta_minutes} min{breakdown} exceeds {max_eta} min limit."
    limit_note = f" (≤ {max_eta} min)" if max_eta is not None else ""
    return "PASS", f"Est. {eta_minutes} min{breakdown}{limit_note}."


def _compute_overall_status(statuses: list[str]) -> str:
    """Strict 6-check verdict: FAIL > UNKNOWN > PASS. Only 6/6 PASS yields PASS."""
    if any(s == "FAIL" for s in statuses):
        return "FAIL"
    if any(s == "UNKNOWN" for s in statuses):
        return "UNKNOWN"
    return "PASS"


def build_dish_trust_report(
    *,
    user_diet: str,
    user_allergens: list[str],
    budget_limit: int | None = None,
    dish: Dish,
    restaurant: Restaurant,
    delivery_fee: int,
    eta_minutes: int | None,
    has_explicit_address: bool = True,
    request_budget: int | None = None,
    default_budget: int | None = None,
    budget_strict: bool = False,
    max_eta: int | None = None,
    prep_minutes: int | None = None,
    travel_minutes: int | None = None,
    dispatch_buffer_minutes: int | None = None,
    taxes: int = 0,
    other_charges: int = 0,
    eta_source: str | None = None,
) -> dict[str, Any]:
    """Deterministically compute explainable 6-check PASS / FAIL / UNKNOWN Trust Layer validation."""
    # 1. Dietary check
    diet_ok, diet_reason = is_dish_diet_compatible(user_diet, dish)
    diet_status = "PASS" if diet_ok else "FAIL"
    diet_detail = (
        "Jain-friendly veg"
        if (diet_ok and normalize_diet(user_diet) == "jain")
        else f"Matches {normalize_diet(user_diet)} ({dish.veg_type})"
        if diet_ok
        else (diet_reason or "Dietary mismatch")
    )

    # 2. Allergen check (strict UNKNOWN when unverified/missing)
    restricted = set(normalize_allergens(user_allergens))
    if not dish.allergen_info_verified or dish.allergens is None:
        allergen_status = "UNKNOWN"
        allergen_detail = "Allergen metadata missing or unverified (fail-closed for safety)."
    else:
        dish_allergens = {normalize_allergen(a) for a in dish.allergens}
        overlap = sorted(restricted & dish_allergens)
        if overlap:
            allergen_status = "FAIL"
            allergen_detail = f"Contains restricted allergen(s): {', '.join(overlap)}."
        else:
            allergen_status = "PASS"
            allergen_detail = (
                "No restricted allergens detected."
                if restricted
                else ("No allergens listed." if not dish_allergens else f"Contains: {', '.join(sorted(dish_allergens))}.")
            )

    # 3. Budget check (clearly distinguishes request budget vs profile default budget)
    eff_req = request_budget
    eff_def = default_budget
    if eff_req is None and eff_def is None and budget_limit is not None:
        eff_def = budget_limit
    budget_status, budget_detail, effective_budget, budget_source, total_with_delivery = _compute_budget_check(
        subtotal=int(dish.price),
        delivery_fee=int(delivery_fee),
        taxes=int(taxes),
        other_charges=int(other_charges),
        request_budget=eff_req,
        default_budget=eff_def,
        budget_strict=budget_strict,
    )

    # 4. Restaurant availability check
    avail_status = "PASS" if restaurant.is_open else "FAIL"
    avail_detail = (
        f"Open ({restaurant.open_hours})." if restaurant.is_open else f"Currently closed ({restaurant.open_hours})."
    )

    # 5. Dish availability check
    if not restaurant.is_open:
        dish_avail_status = "FAIL"
        dish_avail_detail = "Dish unavailable because restaurant is currently closed."
    elif dish.price is None or dish.price <= 0:
        dish_avail_status = "UNKNOWN"
        dish_avail_detail = "Dish pricing metadata missing."
    else:
        dish_avail_status = "PASS"
        dish_avail_detail = f"Listed on active menu (₹{dish.price}, {dish.prep_minutes} min prep)."

    # 6. Estimated delivery time check
    eff_prep = prep_minutes if prep_minutes is not None else dish.prep_minutes
    eta_status, eta_detail = _compute_eta_check(
        eta_minutes=eta_minutes,
        prep_minutes=eff_prep,
        travel_minutes=travel_minutes,
        dispatch_buffer_minutes=dispatch_buffer_minutes,
        has_explicit_address=has_explicit_address,
        max_eta=max_eta,
    )
    resolved_eta_source = eta_source or ("address" if has_explicit_address else "city_center")

    overall = _compute_overall_status(
        [diet_status, allergen_status, budget_status, avail_status, dish_avail_status, eta_status]
    )

    reason_parts = [diet_detail]
    if allergen_status == "PASS":
        reason_parts.append("Verified allergen-safe")
    elif allergen_status == "UNKNOWN":
        reason_parts.append("Allergen data unverified")
    else:
        reason_parts.append(allergen_detail)
    if eta_minutes and eta_minutes > 0:
        reason_parts.append(f"Est. {eta_minutes} min" if has_explicit_address else f"Est. {eta_minutes} min (approx.)")
    else:
        reason_parts.append("ETA unavailable")
    reason_parts.append(f"★{dish.rating:.1f}")
    if dish.spice_level >= 4:
        reason_parts.append(f"Spicy ({dish.spice_level}/5)")
    elif dish.spice_level <= 1:
        reason_parts.append(f"Mild ({dish.spice_level}/5)")

    return {
        "overall_status": overall,
        "dietary": diet_status,
        "allergen": allergen_status,
        "budget": budget_status,
        "availability": avail_status,
        "dish_availability": dish_avail_status,
        "eta_status": eta_status,
        "estimated_eta_minutes": int(eta_minutes) if (eta_minutes is not None and eta_minutes > 0) else 0,
        "prep_minutes": int(eff_prep) if eff_prep is not None else None,
        "travel_minutes": int(travel_minutes) if travel_minutes is not None else None,
        "dispatch_buffer_minutes": int(dispatch_buffer_minutes) if dispatch_buffer_minutes is not None else None,
        "eta_source": resolved_eta_source,
        "subtotal": int(dish.price),
        "delivery_fee": int(delivery_fee),
        "taxes": int(taxes),
        "other_charges": int(other_charges),
        "total_with_delivery": total_with_delivery,
        "request_budget": eff_req,
        "default_budget": eff_def,
        "effective_budget": effective_budget,
        "budget_strict": bool(budget_strict),
        "budget_source": budget_source,
        "recommendation_reason": " • ".join(reason_parts),
        "checks": [
            {"key": "dietary", "label": "Diet", "status": diet_status, "detail": diet_detail},
            {"key": "allergen", "label": "Allergens", "status": allergen_status, "detail": allergen_detail},
            {"key": "budget", "label": "Budget", "status": budget_status, "detail": budget_detail},
            {"key": "availability", "label": "Store Open", "status": avail_status, "detail": avail_detail},
            {"key": "dish_availability", "label": "Dish Live", "status": dish_avail_status, "detail": dish_avail_detail},
            {"key": "eta", "label": "ETA", "status": eta_status, "detail": eta_detail},
        ],
    }


def build_order_trust_report(
    *,
    user_diet: str,
    user_allergens: list[str],
    dishes: list[Dish],
    restaurant: Restaurant | None,
    subtotal: int,
    delivery_fee: int,
    eta_minutes: int | None,
    has_explicit_address: bool,
    request_budget: int | None = None,
    default_budget: int | None = None,
    allow_over_default_budget: bool = False,
    budget_strict: bool = False,
    max_eta: int | None = None,
    prep_minutes: int | None = None,
    travel_minutes: int | None = None,
    dispatch_buffer_minutes: int | None = None,
    taxes: int = 0,
    other_charges: int = 0,
    eta_source: str | None = None,
) -> dict[str, Any]:
    """Build strict 6-check order-level Trust Layer verdict across every item in a cart/preview/order."""
    # 1. Dietary across all items
    diet_failures: list[str] = []
    for d in dishes:
        ok, reason = is_dish_diet_compatible(user_diet, d)
        if not ok:
            diet_failures.append(reason or f"{d.name} violates {user_diet}")
    diet_status = "PASS" if (dishes and not diet_failures) else ("UNKNOWN" if not dishes else "FAIL")
    diet_detail = (
        f"All {len(dishes)} item(s) match {normalize_diet(user_diet)}."
        if diet_status == "PASS"
        else ("; ".join(diet_failures) if diet_failures else "No items in cart.")
    )

    # 2. Allergen across all items (unverified/NULL is ALWAYS UNKNOWN and blocks checkout)
    restricted = set(normalize_allergens(user_allergens))
    allergen_fails: list[str] = []
    allergen_unknowns: list[str] = []
    for d in dishes:
        if not d.allergen_info_verified or d.allergens is None:
            allergen_unknowns.append(f"{d.name} ({d.id})")
            continue
        overlap = sorted(restricted & {normalize_allergen(a) for a in d.allergens})
        if overlap:
            allergen_fails.append(f"{d.name} contains {', '.join(overlap)}")
    if not dishes:
        allergen_status, allergen_detail = "UNKNOWN", "No items in cart."
    elif allergen_fails:
        allergen_status, allergen_detail = "FAIL", "; ".join(allergen_fails)
    elif allergen_unknowns:
        allergen_status = "UNKNOWN"
        allergen_detail = f"Allergen metadata missing/unverified for: {', '.join(allergen_unknowns)}."
    else:
        allergen_status = "PASS"
        allergen_detail = (
            "All items verified allergen-safe." if restricted else "All items have verified allergen metadata."
        )

    # 3. Budget across final payable (request budget overrides profile default; overriding without a limit => UNKNOWN)
    eff_default = None if (allow_over_default_budget and request_budget is None) else default_budget
    budget_status, budget_detail, effective_budget, budget_source, total_amount = _compute_budget_check(
        subtotal=int(subtotal),
        delivery_fee=int(delivery_fee),
        taxes=int(taxes),
        other_charges=int(other_charges),
        request_budget=request_budget,
        default_budget=eff_default,
        budget_strict=budget_strict,
    )

    # 4. Restaurant open check
    if restaurant is None:
        avail_status, avail_detail = "FAIL", "Restaurant not found."
    elif not restaurant.is_open:
        avail_status, avail_detail = "FAIL", f"Currently closed ({restaurant.open_hours})."
    else:
        avail_status, avail_detail = "PASS", f"Open ({restaurant.open_hours})."

    # 5. Dish availability check
    if restaurant is None or not restaurant.is_open:
        dish_avail_status = "FAIL"
        dish_avail_detail = "Items unavailable because restaurant is closed."
    elif not dishes:
        dish_avail_status = "UNKNOWN"
        dish_avail_detail = "Cart is empty."
    elif any(d.restaurant_id != restaurant.id for d in dishes):
        dish_avail_status = "FAIL"
        dish_avail_detail = "Cart contains dishes from a different restaurant."
    elif any(d.price is None or d.price <= 0 for d in dishes):
        dish_avail_status = "UNKNOWN"
        dish_avail_detail = "One or more dishes are missing valid pricing metadata."
    else:
        dish_avail_status = "PASS"
        dish_avail_detail = f"All {len(dishes)} item(s) live on {restaurant.name} menu."

    # 6. ETA check
    eta_status, eta_detail = _compute_eta_check(
        eta_minutes=eta_minutes,
        prep_minutes=prep_minutes,
        travel_minutes=travel_minutes,
        dispatch_buffer_minutes=dispatch_buffer_minutes,
        has_explicit_address=has_explicit_address,
        max_eta=max_eta,
    )
    resolved_eta_source = eta_source or ("address" if has_explicit_address else "city_center")

    overall = _compute_overall_status(
        [diet_status, allergen_status, budget_status, avail_status, dish_avail_status, eta_status]
    )
    blocked = [
        chk["key"]
        for chk in [
            {"key": "dietary", "status": diet_status},
            {"key": "allergen", "status": allergen_status},
            {"key": "budget", "status": budget_status},
            {"key": "availability", "status": avail_status},
            {"key": "dish_availability", "status": dish_avail_status},
            {"key": "eta", "status": eta_status},
        ]
        if chk["status"] != "PASS"
    ]
    summary = (
        "All 6 mandatory safety checks passed — ready to confirm."
        if overall == "PASS"
        else f"Checkout blocked ({overall}): {', '.join(blocked)}."
    )

    return {
        "overall_status": overall,
        "dietary": diet_status,
        "allergen": allergen_status,
        "budget": budget_status,
        "availability": avail_status,
        "dish_availability": dish_avail_status,
        "eta_status": eta_status,
        "estimated_eta_minutes": int(eta_minutes) if (eta_minutes is not None and eta_minutes > 0) else 0,
        "prep_minutes": int(prep_minutes) if prep_minutes is not None else None,
        "travel_minutes": int(travel_minutes) if travel_minutes is not None else None,
        "dispatch_buffer_minutes": int(dispatch_buffer_minutes) if dispatch_buffer_minutes is not None else None,
        "eta_source": resolved_eta_source,
        "subtotal": int(subtotal),
        "delivery_fee": int(delivery_fee),
        "taxes": int(taxes),
        "other_charges": int(other_charges),
        "total_with_delivery": total_amount,
        "request_budget": request_budget,
        "default_budget": default_budget,
        "effective_budget": effective_budget,
        "budget_strict": bool(budget_strict),
        "budget_source": budget_source,
        "recommendation_reason": summary,
        "checks": [
            {"key": "dietary", "label": "Diet", "status": diet_status, "detail": diet_detail},
            {"key": "allergen", "label": "Allergens", "status": allergen_status, "detail": allergen_detail},
            {"key": "budget", "label": "Budget", "status": budget_status, "detail": budget_detail},
            {"key": "availability", "label": "Store Open", "status": avail_status, "detail": avail_detail},
            {"key": "dish_availability", "label": "Dish Live", "status": dish_avail_status, "detail": dish_avail_detail},
            {"key": "eta", "label": "ETA", "status": eta_status, "detail": eta_detail},
        ],
    }


def enforce_trust_report_pass(trust_report: dict[str, Any]) -> None:
    """Strictly block checkout whenever ANY of the 6 mandatory Trust Layer checks is FAIL or UNKNOWN."""
    if trust_report.get("overall_status") == "PASS":
        return

    blocked_checks = [c for c in trust_report.get("checks", []) if c.get("status") != "PASS"]
    blocked_summary = "; ".join(f"{c['label']}={c['status']} ({c['detail']})" for c in blocked_checks)
    failed_keys = {c["key"] for c in blocked_checks if c["status"] == "FAIL"}

    if "availability" in failed_keys:
        code, http_status = "RESTAURANT_CLOSED", 409
    elif "dietary" in failed_keys:
        code, http_status = "DIET_VIOLATION", 422
    elif "allergen" in failed_keys:
        code, http_status = "ALLERGEN_CONFLICT", 422
    elif "budget" in failed_keys:
        code, http_status = "BUDGET_EXCEEDED", 422
    elif "eta" in failed_keys:
        code, http_status = "ETA_EXCEEDED", 422
    elif "dish_availability" in failed_keys:
        code, http_status = "DISH_UNAVAILABLE", 409
    elif any(c["key"] == "allergen" and c["status"] == "UNKNOWN" for c in blocked_checks):
        code, http_status = "ALLERGEN_DATA_MISSING", 422
    else:
        code, http_status = "TRUST_CHECK_UNKNOWN", 422

    raise DomainPolicyError(
        code,
        f"Checkout blocked because not all 6 mandatory Trust Layer checks passed: {blocked_summary}",
        status_code=http_status,
        details={"trust": trust_report, "blocked_checks": blocked_checks},
    )
