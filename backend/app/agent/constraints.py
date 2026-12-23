"""Deterministic natural-language constraint extraction and hard validation for Genie Agent."""

from dataclasses import dataclass, field
import re
from typing import Any

from app.models.catalog import Dish
from app.services.allergens import normalize_allergen, normalize_allergens
from app.services.policy import evaluate_dish_policy

# Strict upper bound phrases: "under ₹300", "below 300", "less than Rs 300"
_STRICT_BUDGET_RE = re.compile(
    r"\b(?:strictly\s+)?(?:under|below|less\s+than|cheaper\s+than|lower\s+than)\s*(?:₹|rs\.?|inr)?\s*(\d{2,6})\b(?!\s*(?:min|mins|minute|minutes|km|kms|hr|hrs|hour|hours|m\b|%|percent))",
    re.IGNORECASE,
)
# Inclusive upper bound phrases: "within ₹300", "up to 300", "max 300", "budget 300"
_INCLUSIVE_BUDGET_RE = re.compile(
    r"\b(?:within|up\s*to|upto|at\s+most|max(?:imum)?(?:\s+budget)?|budget(?:\s+of|\s+is)?)\s*(?:₹|rs\.?|inr)?\s*(\d{2,6})\b(?!\s*(?:min|mins|minute|minutes|km|kms|hr|hrs|hour|hours|m\b|%|percent))",
    re.IGNORECASE,
)
_SYMBOL_BUDGET_RE = re.compile(
    r"(?:₹|rs\.?|inr)\s*(\d{2,6})\b",
    re.IGNORECASE,
)
_BUDGET_LOWER_BOUND_PREFIX_RE = re.compile(
    r"\b(?:above|over|more\s+than|greater\s+than|at\s+least|exceeds?|minimum|min)\s*$",
    re.IGNORECASE,
)

# ETA phrases: "arrives in 30 minutes", "within 25 mins", "under 20 min", "in half an hour"
_ETA_RE = re.compile(
    r"\b(?:arrives?\s+in|deliver(?:ed|y)?\s+(?:in|within)|in\s+(?:about|under|less\s+than)?|within|under|max(?:imum)?|at\s+most|<=?|<)\s*(\d{1,3})\s*(?:min(?:s|ute|utes)?)\b",
    re.IGNORECASE,
)
_ETA_HALF_HOUR_RE = re.compile(r"\b(?:in|within|under)\s+half\s+an\s+hour\b", re.IGNORECASE)
_ETA_ONE_HOUR_RE = re.compile(r"\b(?:in|within|under)\s+(?:an|1|one)\s+hour\b", re.IGNORECASE)

# Spice phrases (negated/low-spice checked BEFORE generic "spicy" to avoid inverting intent)
_EXTRA_SPICY_RE = re.compile(r"\b(?:very\s+spicy|extra\s+spicy|super\s+spicy|fiery|extremely\s+spicy)\b", re.IGNORECASE)
_NOT_TOO_SPICY_RE = re.compile(
    r"\b(?:not\s+too\s+spicy|not\s+very\s+spicy|not\s+so\s+spicy|not\s+overly\s+spicy|"
    r"less\s+spicy|low\s+spice|little\s+spice|light(?:ly)?\s+spiced|not\s+that\s+spicy)\b",
    re.IGNORECASE,
)
_MEDIUM_SPICY_RE = re.compile(r"\b(?:medium\s+spicy|moderately\s+spicy|mildly\s+spicy|lightly\s+spicy)\b", re.IGNORECASE)
_MILD_RE = re.compile(r"\b(?:not\s+spicy|non[- ]?spicy|no\s+spice|mild|bland|zero\s+spice)\b", re.IGNORECASE)
_SPICY_RE = re.compile(r"\b(?:spicy|hot|spicier|masaledar|teekha|tikha)\b", re.IGNORECASE)

# Dietary phrases (guard against matching "non-veg" as "veg")
_JAIN_RE = re.compile(r"\bjain\b", re.IGNORECASE)
_VEGAN_RE = re.compile(r"\bvegan\b", re.IGNORECASE)
_NONVEG_RE = re.compile(r"\b(?:non[- ]?veg(?:etarian)?)\b", re.IGNORECASE)
_VEG_RE = re.compile(r"(?<!non[- ])(?<!non)\b(?:pure\s+veg|vegetarian|veg)\b", re.IGNORECASE)

# Explicit inline allergen exclusions ("no peanuts", "allergic to peanuts and dairy", "gluten-free")
_ALLERGEN_WORDS = (
    "peanuts?|groundnuts?|tree[- ]?nuts?|nuts?|almonds?|cashews?|walnuts?|"
    "dairy|milk|lactose|gluten|wheat|soy(?:a|bean|beans)?|eggs?|shellfish(?:es)?|prawns?|shrimp|crab"
)
_ALLERGEN_SINGLE_RE = re.compile(rf"\b({_ALLERGEN_WORDS})\b", re.IGNORECASE)
_ALLERGEN_CLAUSE_RE = re.compile(
    r"\b(?:no|without|avoid(?:ing)?|allergic\s+to|allergy\s+to|excluding|exclude)\s+([^.;!?\n]+)",
    re.IGNORECASE,
)
_ALLERGEN_CLAUSE_STOP_RE = re.compile(
    r"\b(?:under|below|within|for|in|at|with|from|that|please|i\s+am|i'm|order|find|show|want|need|get)\b",
    re.IGNORECASE,
)
_ALLERGEN_FREE_RE = re.compile(rf"\b({_ALLERGEN_WORDS})[- ]free\b", re.IGNORECASE)


@dataclass
class ParsedConstraints:
    """Structured hard requirements deterministically extracted from the user's message."""

    max_budget: int | None = None
    budget_strict: bool = False
    max_eta: int | None = None
    min_spice: int | None = None
    max_spice: int | None = None
    veg_only: bool = False
    jain_only: bool = False
    extra_allergens: list[str] = field(default_factory=list)

    def has_any(self) -> bool:
        return any(
            [
                self.max_budget is not None,
                self.max_eta is not None,
                self.min_spice is not None,
                self.max_spice is not None,
                self.veg_only,
                self.jain_only,
                bool(self.extra_allergens),
            ]
        )

    def to_dict(self) -> dict[str, Any]:
        out: dict[str, Any] = {}
        if self.max_budget is not None:
            out["max_budget"] = self.max_budget
            out["budget_strict"] = self.budget_strict
        if self.max_eta is not None:
            out["max_eta"] = self.max_eta
        if self.min_spice is not None:
            out["min_spice"] = self.min_spice
        if self.max_spice is not None:
            out["max_spice"] = self.max_spice
        if self.veg_only:
            out["veg_only"] = True
        if self.jain_only:
            out["jain_only"] = True
        if self.extra_allergens:
            out["extra_allergens"] = list(self.extra_allergens)
        return out

    @classmethod
    def from_dict(cls, data: dict[str, Any] | None) -> "ParsedConstraints":
        if not data or not isinstance(data, dict):
            return cls()
        raw_allergens = data.get("extra_allergens")
        allergens = normalize_allergens(raw_allergens) if isinstance(raw_allergens, list) else []
        return cls(
            max_budget=data["max_budget"] if isinstance(data.get("max_budget"), int) and not isinstance(data.get("max_budget"), bool) else None,
            budget_strict=bool(data.get("budget_strict", False)),
            max_eta=data["max_eta"] if isinstance(data.get("max_eta"), int) and not isinstance(data.get("max_eta"), bool) else None,
            min_spice=data["min_spice"] if isinstance(data.get("min_spice"), int) and not isinstance(data.get("min_spice"), bool) else None,
            max_spice=data["max_spice"] if isinstance(data.get("max_spice"), int) and not isinstance(data.get("max_spice"), bool) else None,
            veg_only=bool(data.get("veg_only", False)),
            jain_only=bool(data.get("jain_only", False)),
            extra_allergens=allergens,
        )

    def describe_list(self) -> list[str]:
        parts: list[str] = []
        if self.max_budget is not None:
            op = "<" if self.budget_strict else "≤"
            parts.append(f"total {op} ₹{self.max_budget} (incl. delivery)")
        if self.max_eta is not None:
            parts.append(f"ETA ≤ {self.max_eta} min")
        if self.min_spice is not None and self.max_spice is not None:
            parts.append(f"spice {self.min_spice}–{self.max_spice}/5")
        elif self.min_spice is not None:
            parts.append(f"spicy (≥ {self.min_spice}/5)")
        elif self.max_spice is not None:
            parts.append(f"mild (≤ {self.max_spice}/5)")
        if self.jain_only:
            parts.append("Jain-friendly")
        elif self.veg_only:
            parts.append("vegetarian only")
        if self.extra_allergens:
            parts.append(f"allergen-free: {', '.join(self.extra_allergens)}")
        return parts

    def matches_dish(
        self,
        dish: Dish,
        *,
        user_diet: str,
        user_allergens: list[str],
        delivery_fee: int,
        eta_minutes: int | None,
    ) -> tuple[bool, list[str]]:
        """Validate a dish strictly against profile rules AND all extracted hard constraints."""
        reasons: list[str] = []
        effective_diet = "jain" if self.jain_only else ("veg" if (self.veg_only and user_diet in ("nonveg", "eggetarian")) else user_diet)
        effective_allergens = normalize_allergens(list(user_allergens or []) + list(self.extra_allergens))

        safe, safety_reasons = evaluate_dish_policy(
            user_diet=effective_diet,
            user_allergens=effective_allergens,
            dish=dish,
        )
        if not safe:
            reasons.extend(safety_reasons)

        total = int(dish.price) + int(delivery_fee)
        if self.max_budget is not None:
            if self.budget_strict and total >= self.max_budget:
                reasons.append(f"Total ₹{total} (₹{dish.price} + ₹{delivery_fee} delivery) is not strictly under ₹{self.max_budget}.")
            elif not self.budget_strict and total > self.max_budget:
                reasons.append(f"Total ₹{total} (₹{dish.price} + ₹{delivery_fee} delivery) exceeds ₹{self.max_budget}.")

        if self.max_eta is not None:
            if eta_minutes is None or eta_minutes <= 0:
                reasons.append("Delivery ETA is unavailable; cannot confirm delivery-time limit.")
            elif eta_minutes > self.max_eta:
                reasons.append(f"Est. {eta_minutes} min exceeds requested {self.max_eta} min limit.")

        if self.min_spice is not None and dish.spice_level < self.min_spice:
            reasons.append(f"Spice level {dish.spice_level}/5 is below requested minimum {self.min_spice}/5.")

        if self.max_spice is not None and dish.spice_level > self.max_spice:
            reasons.append(f"Spice level {dish.spice_level}/5 exceeds requested maximum {self.max_spice}/5.")

        return len(reasons) == 0, reasons


def extract_constraints(message: str) -> ParsedConstraints:
    """Deterministically parse explicit hard constraints from a natural-language user message."""
    text = (message or "").strip()
    if not text:
        return ParsedConstraints()

    parsed = ParsedConstraints()

    # 1. Budget (strict "under/below" takes precedence over inclusive "within/up to" and currency mentions)
    strict_match = _STRICT_BUDGET_RE.search(text)
    if strict_match:
        parsed.max_budget = int(strict_match.group(1))
        parsed.budget_strict = True
    else:
        inc_match = _INCLUSIVE_BUDGET_RE.search(text)
        if inc_match:
            parsed.max_budget = int(inc_match.group(1))
            parsed.budget_strict = False
        else:
            sym = _SYMBOL_BUDGET_RE.search(text)
            if sym and not _BUDGET_LOWER_BOUND_PREFIX_RE.search(text[: sym.start()]):
                parsed.max_budget = int(sym.group(1))
                parsed.budget_strict = False

    # 2. ETA limit
    eta_match = _ETA_RE.search(text)
    if eta_match:
        val = int(eta_match.group(1))
        if 1 <= val <= 240:
            parsed.max_eta = val
    elif _ETA_HALF_HOUR_RE.search(text):
        parsed.max_eta = 30
    elif _ETA_ONE_HOUR_RE.search(text):
        parsed.max_eta = 60

    # 3. Spice preference (order matters: check mild/not-too-spicy/medium/extra before generic "spicy")
    if _MILD_RE.search(text):
        parsed.max_spice = 1
    elif _NOT_TOO_SPICY_RE.search(text):
        parsed.max_spice = 2
    elif _MEDIUM_SPICY_RE.search(text):
        parsed.min_spice = 2
        parsed.max_spice = 3
    elif _EXTRA_SPICY_RE.search(text):
        parsed.min_spice = 5
    elif _SPICY_RE.search(text):
        parsed.min_spice = 4

    # 4. Dietary preferences (explicit inline hardening; never relaxes profile)
    found_allergens: set[str] = set()
    if _JAIN_RE.search(text):
        parsed.jain_only = True
        parsed.veg_only = True
    elif _VEGAN_RE.search(text):
        parsed.veg_only = True
        found_allergens.add("dairy")
    elif _VEG_RE.search(text) and not _NONVEG_RE.search(text):
        parsed.veg_only = True

    # 5. Inline allergen exclusions (supports lists like "allergic to peanuts, soy, and shellfish")
    for clause_match in _ALLERGEN_CLAUSE_RE.finditer(text):
        clause = clause_match.group(1)
        stop = _ALLERGEN_CLAUSE_STOP_RE.search(clause)
        if stop:
            clause = clause[: stop.start()]
        for word_match in _ALLERGEN_SINGLE_RE.finditer(clause):
            found_allergens.add(normalize_allergen(word_match.group(1)))
    for match in _ALLERGEN_FREE_RE.finditer(text):
        found_allergens.add(normalize_allergen(match.group(1)))
    if found_allergens:
        parsed.extra_allergens = sorted(found_allergens)

    return parsed


def merge_constraints(prior: ParsedConstraints, current: ParsedConstraints) -> ParsedConstraints:
    """Carry forward active session constraints unless explicitly overridden by the current turn."""
    if not prior.has_any():
        return current
    if not current.has_any():
        return prior

    # Budget: explicit budget in current turn overrides prior budget + strictness together
    if current.max_budget is not None:
        max_budget = current.max_budget
        budget_strict = current.budget_strict
    else:
        max_budget = prior.max_budget
        budget_strict = prior.budget_strict

    # Spice: if current turn sets any spice bound, use current turn's spice bounds
    if current.min_spice is not None or current.max_spice is not None:
        min_spice = current.min_spice
        max_spice = current.max_spice
    else:
        min_spice = prior.min_spice
        max_spice = prior.max_spice

    jain_only = prior.jain_only or current.jain_only
    veg_only = prior.veg_only or current.veg_only or jain_only
    extra_allergens = normalize_allergens(list(prior.extra_allergens) + list(current.extra_allergens))

    return ParsedConstraints(
        max_budget=max_budget,
        budget_strict=budget_strict,
        max_eta=current.max_eta if current.max_eta is not None else prior.max_eta,
        min_spice=min_spice,
        max_spice=max_spice,
        veg_only=veg_only,
        jain_only=jain_only,
        extra_allergens=extra_allergens,
    )
