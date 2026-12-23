"""Canonical dietary and allergen normalization utilities."""

from typing import Iterable

VALID_DIETS = frozenset({"veg", "jain", "eggetarian", "nonveg"})

ALLERGEN_SYNONYMS: dict[str, str] = {
    "peanut": "peanut",
    "peanuts": "peanut",
    "groundnut": "peanut",
    "groundnuts": "peanut",
    "tree_nut": "tree_nut",
    "tree_nuts": "tree_nut",
    "tree nut": "tree_nut",
    "tree nuts": "tree_nut",
    "treenut": "tree_nut",
    "treenuts": "tree_nut",
    "nut": "tree_nut",
    "nuts": "tree_nut",
    "almond": "tree_nut",
    "almonds": "tree_nut",
    "cashew": "tree_nut",
    "cashews": "tree_nut",
    "walnut": "tree_nut",
    "walnuts": "tree_nut",
    "dairy": "dairy",
    "milk": "dairy",
    "lactose": "dairy",
    "gluten": "gluten",
    "wheat": "gluten",
    "soy": "soy",
    "soya": "soy",
    "soybean": "soy",
    "soybeans": "soy",
    "egg": "egg",
    "eggs": "egg",
    "shellfish": "shellfish",
    "shellfishes": "shellfish",
    "prawn": "shellfish",
    "prawns": "shellfish",
    "shrimp": "shellfish",
    "crab": "shellfish",
}


def normalize_diet(diet: str) -> str:
    """Normalize and validate user dietary preference."""
    cleaned = diet.strip().lower()
    aliases = {
        "vegetarian": "veg",
        "egg": "eggetarian",
        "non-veg": "nonveg",
        "non_veg": "nonveg",
    }
    cleaned = aliases.get(cleaned, cleaned)
    if cleaned not in VALID_DIETS:
        raise ValueError(f"Unsupported diet '{diet}'. Expected one of: {sorted(VALID_DIETS)}")
    return cleaned


def normalize_allergen(raw: str) -> str:
    """Map plural/synonym allergen labels to canonical dataset keys."""
    key = raw.strip().lower().replace("-", "_")
    return ALLERGEN_SYNONYMS.get(key, key)


def normalize_allergens(items: Iterable[str] | None) -> list[str]:
    """Return sorted deduplicated list of canonical allergen tokens."""
    if not items:
        return []
    seen: set[str] = set()
    result: list[str] = []
    for item in items:
        if not item or not item.strip():
            continue
        norm = normalize_allergen(item)
        if norm not in seen:
            seen.add(norm)
            result.append(norm)
    return sorted(result)
