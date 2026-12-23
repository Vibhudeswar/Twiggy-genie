"""Agent tool declarations, Commerce service bridge, constraint enforcement, and Confirmation Gate."""

from dataclasses import dataclass, field
import json
import logging
import re
import time
import uuid
from typing import Any

from google.genai import types
from sqlalchemy import select
from sqlalchemy.orm import Session, selectinload

from app.agent.constraints import ParsedConstraints
from app.agent.prompts import wrap_untrusted_vendor_text
from app.models.agent import AgentSession
from app.models.catalog import Dish
from app.models.user import User
from app.schemas.agent import ToolTraceOut
from app.schemas.commerce import DishOut, OrderOut, OrderPreviewOut
from app.services import commerce
from app.services.allergens import normalize_allergens, normalize_diet
from app.services.eta import compute_delivery_fee, compute_eta_breakdown, compute_road_distance_km
from app.services.policy import DomainPolicyError, is_dish_diet_compatible

logger = logging.getLogger("twiggy_genie.agent.tools")

TOOL_STATUS_LABELS: dict[str, str] = {
    "search_restaurants": "Searching restaurants & verified matching dishes",
    "get_menu": "Checking menu, constraints & safety rules",
    "add_to_cart": "Validating constraints and updating cart",
    "update_cart_item": "Updating cart quantity",
    "remove_cart_item": "Removing item from cart",
    "clear_cart": "Clearing cart",
    "view_cart": "Checking current cart",
    "update_diet_preference": "Updating diet preference and revalidating cart",
    "preview_order": "Running 6-check Trust Layer & preparing preview",
    "place_order": "Verifying confirmation, Trust Layer & placing order",
    "track_order": "Checking live order status",
    "cancel_order": "Processing order cancellation",
}

CONFIRM_AFFIRMATIVE_RE = re.compile(
    r"\b(yes|yeah|yep|confirm|confirmed|place\s+(?:the\s+)?order|go\s+ahead|proceed|book\s+it|ok(?:ay)?\s*,?\s*(?:place|confirm|proceed))\b",
    re.IGNORECASE,
)
CONFIRM_NEGATIVE_RE = re.compile(
    r"\b(no|don't|do\s+not|never|cancel|stop|wait|change|swap|swapping|remove|removing|instead|actually|"
    r"but|cheaper|spicier|milder|add|adding|update|make\s+it|only\s+(?:if|after|when|once)|also|plus|more|less|"
    r"without|except|how|what|why|if|maybe|perhaps|probably|possibly|might|unsure|not\s+sure|later|think\s+about)\b",
    re.IGNORECASE,
)
_BENIGN_CONFIRM_PHRASES_RE = re.compile(
    r"\b(?:no\s+more\s+changes|nothing\s+else|no\s+changes)\b",
    re.IGNORECASE,
)


def is_explicit_confirmation_message(message: str) -> bool:
    """Return True only when user message expresses clear affirmative intent without questions, hedging, or modifications."""
    text = (message or "").strip()
    if not text or text.endswith("?"):
        return False
    scrubbed = _BENIGN_CONFIRM_PHRASES_RE.sub("", text)
    if CONFIRM_NEGATIVE_RE.search(scrubbed):
        return False
    return bool(CONFIRM_AFFIRMATIVE_RE.search(scrubbed))


def build_gemini_tools() -> list[types.Tool]:
    """Declare typed commerce & profile tools for Gemini function calling."""
    declarations = [
        types.FunctionDeclaration(
            name="search_restaurants",
            description="Search open restaurants in a city respecting diet, allergens, budget, spice, rating, and ETA. Returns top matching_dishes directly.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "city": {"type": "string", "description": "City name (defaults to user profile city)."},
                    "cuisine": {"type": "string", "description": "Cuisine filter, e.g., South Indian, North Indian, Chinese, Biryani, Desserts, Healthy, Seafood, Street Food."},
                    "query": {"type": "string", "description": "Optional restaurant name, cuisine keyword, or safe dish name (searches all three in one call)."},
                    "veg_only": {"type": "boolean", "description": "Restrict to vegetarian dishes."},
                    "jain_only": {"type": "boolean", "description": "Restrict to Jain-friendly vegetarian dishes."},
                    "max_budget": {"type": "integer", "description": "Max total budget in INR including delivery fee."},
                    "budget_strict": {"type": "boolean", "description": "True for strict 'under' budget (<), false for inclusive (<=)."},
                    "min_rating": {"type": "number", "description": "Minimum rating (0 to 5)."},
                    "max_eta": {"type": "integer", "description": "Maximum ETA in minutes."},
                    "min_spice": {"type": "integer", "description": "Minimum spice level (0 to 5)."},
                    "max_spice": {"type": "integer", "description": "Maximum spice level (0 to 5)."},
                    "sort_by": {"type": "string", "enum": ["rating", "eta", "delivery_fee", "price_band"]},
                    "limit": {"type": "integer", "description": "Max results (default 10)."},
                },
            },
        ),
        types.FunctionDeclaration(
            name="get_menu",
            description="Fetch safe dishes from a restaurant's menu filtered by user diet, allergens, budget, spice, and ETA.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "restaurant_id": {"type": "string", "description": "Exact restaurant ID like R001."},
                    "veg_only": {"type": "boolean"},
                    "jain_only": {"type": "boolean"},
                    "min_spice": {"type": "integer"},
                    "max_spice": {"type": "integer"},
                    "max_price": {"type": "integer", "description": "Max dish price alone (before delivery fee)."},
                    "max_budget": {"type": "integer", "description": "Max total payable including delivery fee."},
                    "budget_strict": {"type": "boolean"},
                    "max_eta": {"type": "integer"},
                    "query": {"type": "string", "description": "Substring filter on dish name."},
                    "sort_by": {"type": "string", "enum": ["price_asc", "price_desc", "rating", "prep_minutes"]},
                },
                "required": ["restaurant_id"],
            },
        ),
        types.FunctionDeclaration(
            name="add_to_cart",
            description="Add a specific dish by dish_id to the user's cart after policy and constraint validation.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "dish_id": {"type": "string", "description": "Exact dish ID like D0001."},
                    "quantity": {"type": "integer", "description": "Quantity >= 1."},
                    "max_budget": {"type": "integer"},
                    "budget_strict": {"type": "boolean"},
                    "ignore_default_budget": {"type": "boolean", "description": "Only true when user explicitly requests an order above their default budget."},
                },
                "required": ["dish_id"],
            },
        ),
        types.FunctionDeclaration(
            name="update_cart_item",
            description="Update quantity of a dish already in the cart (0 removes it).",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "dish_id": {"type": "string"},
                    "quantity": {"type": "integer"},
                    "max_budget": {"type": "integer"},
                    "budget_strict": {"type": "boolean"},
                    "ignore_default_budget": {"type": "boolean"},
                },
                "required": ["dish_id", "quantity"],
            },
        ),
        types.FunctionDeclaration(
            name="remove_cart_item",
            description="Remove a dish from the cart.",
            parameters_json_schema={
                "type": "object",
                "properties": {"dish_id": {"type": "string"}},
                "required": ["dish_id"],
            },
        ),
        types.FunctionDeclaration(
            name="clear_cart",
            description="Remove all items from the user's cart.",
            parameters_json_schema={"type": "object", "properties": {}},
        ),
        types.FunctionDeclaration(
            name="view_cart",
            description="Inspect current cart items, pricing breakdown, ETA breakdown, and Trust Layer status.",
            parameters_json_schema={"type": "object", "properties": {}},
        ),
        types.FunctionDeclaration(
            name="update_diet_preference",
            description="Update the user's dietary preference (veg, jain, eggetarian, nonveg) and revalidate cart items.",
            parameters_json_schema={
                "type": "object",
                "properties": {"diet": {"type": "string", "enum": ["veg", "jain", "eggetarian", "nonveg"]}},
                "required": ["diet"],
            },
        ),
        types.FunctionDeclaration(
            name="preview_order",
            description="Validate all 6 Trust Layer checks and generate a confirmation_id to show the user before placing an order.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "max_budget": {"type": "integer"},
                    "budget_strict": {"type": "boolean"},
                    "max_eta": {"type": "integer"},
                    "allow_over_default_budget": {"type": "boolean"},
                },
            },
        ),
        types.FunctionDeclaration(
            name="place_order",
            description="Place an order using confirmation_id ONLY after the user explicitly confirmed the preview.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "confirmation_id": {"type": "string", "description": "Exact confirmation_id returned by preview_order."},
                    "high_value_confirmed": {"type": "boolean", "description": "Set true ONLY after the user explicitly confirmed an order total above ₹2,000."},
                },
                "required": ["confirmation_id"],
            },
        ),
        types.FunctionDeclaration(
            name="track_order",
            description="Track an order owned by the user by order_id.",
            parameters_json_schema={
                "type": "object",
                "properties": {"order_id": {"type": "string"}},
                "required": ["order_id"],
            },
        ),
        types.FunctionDeclaration(
            name="cancel_order",
            description="Cancel an order owned by the user if still cancellable.",
            parameters_json_schema={
                "type": "object",
                "properties": {
                    "order_id": {"type": "string"},
                    "reason": {"type": "string"},
                },
                "required": ["order_id"],
            },
        ),
    ]
    return [types.Tool(function_declarations=declarations)]


@dataclass
class AgentExecutionState:
    """Mutable per-turn state tracking constraints, previews, placed orders, caches, and confirmation gates."""

    user: User
    session: AgentSession
    user_message: str
    prior_pending_confirmation_id: uuid.UUID | None
    parsed_constraints: ParsedConstraints = field(default_factory=ParsedConstraints)
    created_preview_this_turn: bool = False
    latest_preview: OrderPreviewOut | None = None
    placed_order: OrderOut | None = None
    recommended_dishes: list[DishOut] = field(default_factory=list)
    cart_synced_dishes: bool = False
    traces: list[ToolTraceOut] = field(default_factory=list)
    read_cache: dict[str, dict[str, Any]] = field(default_factory=dict)
    cache_hits: int = 0
    tool_latency_ms: int = 0


def _quarantine_restaurant_payload(rest_dict: dict[str, Any]) -> dict[str, Any]:
    """Quarantine restaurant description & scan name for prompt-injection phrases."""
    bio = wrap_untrusted_vendor_text(rest_dict.pop("description", ""))
    name_check = wrap_untrusted_vendor_text(str(rest_dict.get("name", "")))
    if name_check["contains_injection_attempt"]:
        bio["contains_injection_attempt"] = True
        rest_dict["name"] = name_check["untrusted_vendor_bio"]
    rest_dict["vendor_info"] = bio
    return rest_dict


def _sanitize_args(args: dict[str, Any]) -> dict[str, Any]:
    """Strip any unexpected sensitive keys before storing/emitting traces."""
    blocked = {"token", "password", "secret", "authorization", "user_id"}
    return {k: v for k, v in (args or {}).items() if k.lower() not in blocked}


def _require_non_empty_str(args: dict[str, Any], key: str) -> str:
    val = args.get(key)
    if not isinstance(val, str) or not val.strip():
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Missing or invalid required argument '{key}' (expected a non-empty string).",
            status_code=400,
            details={"argument": key, "expected": "non-empty string", "received_keys": sorted(args.keys())},
        )
    return val.strip()


def _require_uuid(args: dict[str, Any], key: str) -> uuid.UUID:
    raw = _require_non_empty_str(args, key)
    try:
        return uuid.UUID(raw)
    except ValueError as exc:
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Argument '{key}' must be a valid UUID string.",
            status_code=400,
            details={"argument": key, "expected": "UUID string"},
        ) from exc


def _require_int(
    args: dict[str, Any],
    key: str,
    *,
    default: int | None = None,
    min_val: int | None = None,
    max_val: int | None = None,
) -> int:
    if key not in args or args[key] is None:
        if default is not None:
            return default
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Missing required integer argument '{key}'.",
            status_code=400,
            details={"argument": key, "expected": "integer", "received_keys": sorted(args.keys())},
        )
    raw = args[key]
    if isinstance(raw, bool):
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Argument '{key}' must be an integer, not a boolean.",
            status_code=400,
            details={"argument": key, "expected": "integer"},
        )
    if isinstance(raw, int):
        val = raw
    elif isinstance(raw, str) and re.fullmatch(r"-?\d+", raw.strip()):
        val = int(raw.strip())
    else:
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Argument '{key}' must be a valid integer.",
            status_code=400,
            details={"argument": key, "expected": "integer"},
        )
    if min_val is not None and val < min_val:
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Argument '{key}' must be >= {min_val}.",
            status_code=400,
            details={"argument": key, "min": min_val},
        )
    if max_val is not None and val > max_val:
        raise DomainPolicyError(
            "INVALID_ARGUMENTS",
            f"Argument '{key}' must be <= {max_val}.",
            status_code=400,
            details={"argument": key, "max": max_val},
        )
    return val


def _merge_max(parsed_val: int | None, llm_val: Any) -> int | None:
    """Never allow the LLM to relax an explicit upper-bound constraint."""
    llm_int = int(llm_val) if isinstance(llm_val, int) and not isinstance(llm_val, bool) else None
    if parsed_val is not None and llm_int is not None:
        return min(parsed_val, llm_int)
    return parsed_val if parsed_val is not None else llm_int


def _merge_min(parsed_val: int | None, llm_val: Any) -> int | None:
    """Never allow the LLM to relax an explicit lower-bound constraint."""
    llm_int = int(llm_val) if isinstance(llm_val, int) and not isinstance(llm_val, bool) else None
    if parsed_val is not None and llm_int is not None:
        return max(parsed_val, llm_int)
    return parsed_val if parsed_val is not None else llm_int


def _sync_recommended_dishes_with_cart(db: Session, state: AgentExecutionState) -> None:
    """Keep recommendation Trust Layer cards synced with the actual cart dishes so they never contradict."""
    cart = commerce._get_or_create_cart(db, state.user.id)
    if not cart.items or not cart.restaurant_id:
        state.recommended_dishes = []
        state.cart_synced_dishes = False
        return
    synced: list[DishOut] = []
    pc = state.parsed_constraints
    for it in cart.items:
        dish = db.scalar(select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == it.dish_id))
        if not dish or not dish.restaurant:
            continue
        addr = commerce._get_user_delivery_address(state.user, dish.restaurant.city)
        has_explicit_addr = addr.get("label") != "City Center"
        dist_km = compute_road_distance_km(dish.restaurant.lat, dish.restaurant.lng, addr["lat"], addr["lng"])
        delivery_fee = compute_delivery_fee(dist_km)
        synced.append(
            commerce._dish_to_out(
                dish,
                dish.restaurant,
                effective_diet="jain" if pc.jain_only else ("veg" if (pc.veg_only and state.user.profile.diet in ("nonveg", "eggetarian")) else state.user.profile.diet),
                effective_allergens=normalize_allergens(list(state.user.profile.allergens or []) + list(pc.extra_allergens)),
                dist_km=dist_km,
                delivery_fee=delivery_fee,
                has_explicit_addr=has_explicit_addr,
                request_budget=pc.max_budget,
                default_budget=state.user.profile.default_budget,
                budget_strict=pc.budget_strict,
                max_eta=pc.max_eta,
            )
        )
    state.recommended_dishes = synced
    state.cart_synced_dishes = True


def _dish_passes_constraints(dish_out: DishOut, pc: ParsedConstraints) -> bool:
    """Verify a serialized DishOut strictly passes every active Trust Layer check & constraint."""
    if dish_out.trust is None:
        return False
    if dish_out.trust.overall_status == "FAIL":
        return False
    if pc.min_spice is not None and dish_out.spice_level < pc.min_spice:
        return False
    if pc.max_spice is not None and dish_out.spice_level > pc.max_spice:
        return False
    if pc.max_eta is not None and (dish_out.estimated_eta_minutes is None or dish_out.estimated_eta_minutes > pc.max_eta):
        return False
    if pc.max_budget is not None:
        total = dish_out.total_with_delivery or dish_out.trust.total_with_delivery
        if pc.budget_strict and total >= pc.max_budget:
            return False
        if not pc.budget_strict and total > pc.max_budget:
            return False
    if pc.jain_only and (dish_out.veg_type != "veg" or not dish_out.jain_friendly):
        return False
    if pc.veg_only and dish_out.veg_type != "veg":
        return False
    return True


def _merge_search_filters(clean_args: dict[str, Any], pc: ParsedConstraints) -> dict[str, Any]:
    return {
        "city": clean_args.get("city"),
        "cuisine": clean_args.get("cuisine"),
        "query": clean_args.get("query"),
        "veg_only": bool(clean_args.get("veg_only", False)) or pc.veg_only,
        "jain_only": bool(clean_args.get("jain_only", False)) or pc.jain_only,
        "max_budget": _merge_max(pc.max_budget, clean_args.get("max_budget")),
        "budget_strict": pc.budget_strict if pc.max_budget is not None else bool(clean_args.get("budget_strict", False)),
        "min_rating": clean_args.get("min_rating"),
        "max_eta": _merge_max(pc.max_eta, clean_args.get("max_eta")),
        "min_spice": _merge_min(pc.min_spice, clean_args.get("min_spice")),
        "max_spice": _merge_max(pc.max_spice, clean_args.get("max_spice")),
        "sort_by": clean_args.get("sort_by"),
        "limit": _require_int(clean_args, "limit", default=10, min_val=1, max_val=50),
    }


def _merge_menu_filters(clean_args: dict[str, Any], pc: ParsedConstraints) -> dict[str, Any]:
    return {
        "veg_only": bool(clean_args.get("veg_only", False)) or pc.veg_only,
        "jain_only": bool(clean_args.get("jain_only", False)) or pc.jain_only,
        "min_spice": _merge_min(pc.min_spice, clean_args.get("min_spice")),
        "max_spice": _merge_max(pc.max_spice, clean_args.get("max_spice")),
        "max_price": clean_args.get("max_price"),
        "max_budget": _merge_max(pc.max_budget, clean_args.get("max_budget")),
        "budget_strict": pc.budget_strict if pc.max_budget is not None else bool(clean_args.get("budget_strict", False)),
        "max_eta": _merge_max(pc.max_eta, clean_args.get("max_eta")),
        "query": clean_args.get("query"),
        "sort_by": clean_args.get("sort_by"),
    }


def execute_agent_tool(
    db: Session,
    state: AgentExecutionState,
    tool_name: str,
    args: dict[str, Any],
) -> dict[str, Any]:
    """Execute a tool through the shared Commerce + Policy layer with Python safety & constraint gates."""
    t0 = time.perf_counter()
    clean_args = _sanitize_args(args)
    status = "ok"
    summary = ""
    result_payload: dict[str, Any]
    pc = state.parsed_constraints

    try:
        if tool_name == "search_restaurants":
            merged = _merge_search_filters(clean_args, pc)
            cache_key = f"search:{json.dumps(merged, sort_keys=True, default=str)}"
            if cache_key in state.read_cache:
                state.cache_hits += 1
                result_payload = state.read_cache[cache_key]
                summary = f"Reused cached search ({result_payload['count']} restaurant(s))."
            else:
                rows = commerce.search_restaurants(
                    db,
                    state.user,
                    city=merged["city"],
                    cuisine=merged["cuisine"],
                    query=merged["query"],
                    veg_only=merged["veg_only"],
                    jain_only=merged["jain_only"],
                    max_budget=merged["max_budget"],
                    budget_strict=merged["budget_strict"],
                    min_rating=merged["min_rating"],
                    max_eta=merged["max_eta"],
                    min_spice=merged["min_spice"],
                    max_spice=merged["max_spice"],
                    extra_allergens=pc.extra_allergens,
                    sort_by=merged["sort_by"],
                    include_matching_dishes=True,
                    matching_dish_limit=3,
                    limit=merged["limit"],
                )
                quarantined = [_quarantine_restaurant_payload(r.model_dump()) for r in rows]
                if not state.cart_synced_dishes:
                    existing_ids = {d.id for d in state.recommended_dishes}
                    for r_obj in rows:
                        for d_obj in r_obj.matching_dishes:
                            if (
                                d_obj.id not in existing_ids
                                and len(state.recommended_dishes) < 4
                                and _dish_passes_constraints(d_obj, pc)
                            ):
                                state.recommended_dishes.append(d_obj)
                                existing_ids.add(d_obj.id)
                result_payload = {
                    "restaurants": quarantined,
                    "count": len(quarantined),
                    "applied_constraints": pc.to_dict(),
                }
                state.read_cache[cache_key] = result_payload
                summary = f"Found {len(quarantined)} matching restaurant(s)."

        elif tool_name == "get_menu":
            restaurant_id = _require_non_empty_str(clean_args, "restaurant_id")
            merged = _merge_menu_filters(clean_args, pc)
            cache_key = f"menu:{restaurant_id}:{json.dumps(merged, sort_keys=True, default=str)}"
            if cache_key in state.read_cache:
                state.cache_hits += 1
                result_payload = state.read_cache[cache_key]
                summary = f"Reused cached menu for {restaurant_id} ({len(result_payload.get('dishes', []))} dish(es))."
            else:
                menu = commerce.get_menu(
                    db,
                    state.user,
                    restaurant_id=restaurant_id,
                    safe_only=True,
                    veg_only=merged["veg_only"],
                    jain_only=merged["jain_only"],
                    min_spice=merged["min_spice"],
                    max_spice=merged["max_spice"],
                    max_price=merged["max_price"],
                    max_budget=merged["max_budget"],
                    budget_strict=merged["budget_strict"],
                    max_eta=merged["max_eta"],
                    extra_allergens=pc.extra_allergens,
                    query=merged["query"],
                    sort_by=merged["sort_by"],
                )
                menu_dict = menu.model_dump()
                _quarantine_restaurant_payload(menu_dict["restaurant"])
                for d_entry in menu_dict["dishes"]:
                    dn_check = wrap_untrusted_vendor_text(str(d_entry.get("name", "")))
                    if dn_check["contains_injection_attempt"]:
                        d_entry["name"] = dn_check["untrusted_vendor_bio"]
                        d_entry["injection_flagged"] = True
                # Only surface strictly constraint-compliant dishes (never dump unfiltered menu[:4]!)
                if not state.cart_synced_dishes:
                    existing_ids = {d.id for d in state.recommended_dishes}
                    for dish_obj in menu.dishes:
                        if (
                            dish_obj.id not in existing_ids
                            and len(state.recommended_dishes) < 4
                            and _dish_passes_constraints(dish_obj, pc)
                        ):
                            state.recommended_dishes.append(dish_obj)
                            existing_ids.add(dish_obj.id)
                result_payload = menu_dict
                state.read_cache[cache_key] = result_payload
                summary = f"Loaded {len(menu.dishes)} matching safe dish(es) from {menu.restaurant.name} ({menu.filtered_unsafe_count} unsafe filtered)."

        elif tool_name == "add_to_cart":
            dish_id = _require_non_empty_str(clean_args, "dish_id")
            quantity = _require_int(clean_args, "quantity", default=1, min_val=1, max_val=50)
            # Validate explicit request constraints (spice, ETA, strict budget, diet, inline allergens)
            if pc.has_any():
                dish_row = db.scalar(select(Dish).options(selectinload(Dish.restaurant)).where(Dish.id == dish_id))
                if dish_row and dish_row.restaurant:
                    addr = commerce._get_user_delivery_address(state.user, dish_row.restaurant.city)
                    dist_km = compute_road_distance_km(
                        dish_row.restaurant.lat, dish_row.restaurant.lng, addr["lat"], addr["lng"]
                    )
                    fee = compute_delivery_fee(dist_km)
                    eta_min = compute_eta_breakdown(dish_row.prep_minutes, dist_km)["eta_minutes"]
                    ok, reasons = pc.matches_dish(
                        dish_row,
                        user_diet=state.user.profile.diet,
                        user_allergens=state.user.profile.allergens or [],
                        delivery_fee=fee,
                        eta_minutes=eta_min,
                    )
                    if not ok:
                        raise DomainPolicyError(
                            "CONSTRAINT_VIOLATION",
                            f"Dish '{dish_row.name}' ({dish_row.id}) does not match your request: {' '.join(reasons)}",
                            status_code=422,
                            details={"dish_id": dish_row.id, "reasons": reasons},
                        )

            eff_max_budget = _merge_max(pc.max_budget, clean_args.get("max_budget"))
            eff_strict = pc.budget_strict if pc.max_budget is not None else bool(clean_args.get("budget_strict", False))
            cart = commerce.add_to_cart(
                db,
                state.user,
                dish_id=dish_id,
                quantity=quantity,
                max_budget=eff_max_budget,
                budget_strict=eff_strict,
                ignore_default_budget=bool(clean_args.get("ignore_default_budget", False)),
            )
            _sync_recommended_dishes_with_cart(db, state)
            result_payload = cart.model_dump(mode="json")
            summary = f"Cart updated: {len(cart.items)} item(s), total ₹{cart.total_amount}, ETA {cart.eta_minutes}m."

        elif tool_name == "update_cart_item":
            dish_id = _require_non_empty_str(clean_args, "dish_id")
            quantity = _require_int(clean_args, "quantity", min_val=0, max_val=50)
            eff_max_budget = _merge_max(pc.max_budget, clean_args.get("max_budget"))
            eff_strict = pc.budget_strict if pc.max_budget is not None else bool(clean_args.get("budget_strict", False))
            cart = commerce.update_cart_item(
                db,
                state.user,
                dish_id=dish_id,
                quantity=quantity,
                max_budget=eff_max_budget,
                budget_strict=eff_strict,
                ignore_default_budget=bool(clean_args.get("ignore_default_budget", False)),
            )
            _sync_recommended_dishes_with_cart(db, state)
            result_payload = cart.model_dump(mode="json")
            summary = f"Updated cart quantity; total ₹{cart.total_amount}."

        elif tool_name == "remove_cart_item":
            dish_id = _require_non_empty_str(clean_args, "dish_id")
            cart = commerce.remove_cart_item(db, state.user, dish_id=dish_id)
            _sync_recommended_dishes_with_cart(db, state)
            result_payload = cart.model_dump(mode="json")
            summary = f"Removed item; cart has {len(cart.items)} item(s)."

        elif tool_name == "clear_cart":
            cart = commerce.clear_cart(db, state.user)
            state.recommended_dishes = []
            state.cart_synced_dishes = False
            state.session.active_constraints = {}
            db.commit()
            result_payload = cart.model_dump(mode="json")
            summary = "Cart cleared."

        elif tool_name == "view_cart":
            cart = commerce.view_cart(
                db,
                state.user,
                max_budget=pc.max_budget,
                budget_strict=pc.budget_strict,
                max_eta=pc.max_eta,
            )
            result_payload = cart.model_dump(mode="json")
            summary = f"Cart has {len(cart.items)} item(s), total ₹{cart.total_amount}."

        elif tool_name == "update_diet_preference":
            raw_diet = _require_non_empty_str(clean_args, "diet")
            new_diet = normalize_diet(raw_diet)
            old_diet = state.user.profile.diet
            removed: list[str] = []
            try:
                state.user.profile.diet = new_diet
                db.add(state.user.profile)

                # Revalidate every item currently in the cart atomically in the same transaction
                cart_obj = commerce._get_or_create_cart(db, state.user.id, lock=True)
                remaining_count = len(cart_obj.items)
                for item in list(cart_obj.items):
                    ok, _ = is_dish_diet_compatible(new_diet, item.dish)
                    if not ok:
                        removed.append(f"{item.dish.name} ({item.dish_id})")
                        db.delete(item)
                        remaining_count -= 1
                if remaining_count == 0:
                    cart_obj.restaurant_id = None
                if new_diet != old_diet or removed:
                    cart_obj.version += 1
                    commerce._clear_pending_confirmations(db, state.user.id)
                db.commit()
            except Exception:
                db.rollback()
                state.user.profile.diet = old_diet
                raise

            state.read_cache.clear()
            updated_cart = commerce.view_cart(db, state.user)
            _sync_recommended_dishes_with_cart(db, state)
            result_payload = {
                "diet": new_diet,
                "removed_incompatible_items": removed,
                "cart": updated_cart.model_dump(mode="json"),
            }
            summary = f"Diet set to {new_diet}; removed {len(removed)} incompatible item(s)."

        elif tool_name == "preview_order":
            eff_max_budget = _merge_max(pc.max_budget, clean_args.get("max_budget"))
            eff_strict = pc.budget_strict if pc.max_budget is not None else bool(clean_args.get("budget_strict", False))
            eff_max_eta = _merge_max(pc.max_eta, clean_args.get("max_eta"))
            preview = commerce.preview_order(
                db,
                state.user,
                max_budget=eff_max_budget,
                budget_strict=eff_strict,
                max_eta=eff_max_eta,
                allow_over_default_budget=bool(clean_args.get("allow_over_default_budget", False)),
            )
            state.session.pending_confirmation_id = preview.confirmation_id
            state.created_preview_this_turn = True
            state.latest_preview = preview
            db.commit()
            _sync_recommended_dishes_with_cart(db, state)
            result_payload = preview.model_dump(mode="json")
            summary = (
                f"Preview ready: ₹{preview.total_amount}, ETA {preview.eta_minutes}m, "
                f"trust={preview.trust.overall_status if preview.trust else 'UNKNOWN'}, "
                f"high_value={preview.requires_high_value_confirm}."
            )

        elif tool_name == "place_order":
            # PYTHON CONFIRMATION GATE (cannot be bypassed by LLM prompt injection!)
            if state.prior_pending_confirmation_id is None or state.created_preview_this_turn:
                status = "blocked"
                summary = "Blocked place_order: preview must be presented to the user before explicit confirmation."
                result_payload = {
                    "error": "CONFIRMATION_REQUIRED",
                    "message": "Stop and present the order preview to the user first. Ask for explicit confirmation in the next turn before calling place_order.",
                }
            elif not is_explicit_confirmation_message(state.user_message):
                status = "blocked"
                summary = "Blocked place_order: current user message is not an explicit confirmation."
                result_payload = {
                    "error": "EXPLICIT_CONFIRMATION_REQUIRED",
                    "message": "User message did not explicitly confirm placing the order. Ask the user to confirm clearly.",
                }
            else:
                try:
                    conf_uuid = uuid.UUID(str(clean_args["confirmation_id"]))
                except (KeyError, ValueError, TypeError):
                    status = "blocked"
                    summary = "Blocked place_order: malformed confirmation_id."
                    result_payload = {
                        "error": "INVALID_CONFIRMATION_ID",
                        "message": "confirmation_id must be a valid UUID returned by preview_order.",
                    }
                else:
                    if conf_uuid != state.prior_pending_confirmation_id:
                        status = "blocked"
                        summary = "Blocked place_order: confirmation_id does not match the active preview shown to the user."
                        result_payload = {
                            "error": "CONFIRMATION_MISMATCH",
                            "message": "The confirmation_id does not match the latest preview shown to the user. Preview the cart again and request explicit confirmation.",
                        }
                    else:
                        order = commerce.place_order(
                            db,
                            state.user,
                            confirmation_id=conf_uuid,
                            high_value_confirmed=bool(clean_args.get("high_value_confirmed", False)),
                        )
                        state.session.pending_confirmation_id = None
                        state.session.active_constraints = {}
                        state.latest_preview = None
                        state.placed_order = order
                        state.recommended_dishes = []
                        state.cart_synced_dishes = False
                        db.commit()
                        result_payload = order.model_dump(mode="json")
                        summary = f"Order {order.id} placed (₹{order.total_amount}, ETA {order.eta_minutes}m)."

        elif tool_name == "track_order":
            order_uuid = _require_uuid(clean_args, "order_id")
            order = commerce.track_order(db, state.user, order_uuid)
            result_payload = order.model_dump(mode="json")
            summary = f"Order {order.id} status: {order.status}."

        elif tool_name == "cancel_order":
            order_uuid = _require_uuid(clean_args, "order_id")
            order = commerce.cancel_order(
                db,
                state.user,
                order_uuid,
                reason=str(clean_args.get("reason", "Cancelled by user")),
            )
            result_payload = order.model_dump(mode="json")
            summary = f"Order {order.id} cancelled."

        else:
            status = "error"
            summary = f"Unknown tool '{tool_name}'."
            result_payload = {"error": "UNKNOWN_TOOL", "message": summary}

    except DomainPolicyError as exc:
        status = "error" if exc.code == "INVALID_ARGUMENTS" else "blocked"
        summary = f"{exc.code}: {exc.message}"
        result_payload = {"error": exc.code, "message": exc.message, "details": exc.details}
    except Exception as exc:
        logger.exception("Unexpected error executing agent tool %s", tool_name, exc_info=exc)
        status = "error"
        summary = "Tool execution failed due to an internal error."
        result_payload = {"error": "TOOL_EXECUTION_ERROR", "message": summary}

    duration_ms = int((time.perf_counter() - t0) * 1000)
    state.tool_latency_ms += duration_ms
    state.traces.append(
        ToolTraceOut(
            tool_name=tool_name,
            status=status,
            summary=summary,
            args=clean_args,
            duration_ms=duration_ms,
        )
    )
    return result_payload
