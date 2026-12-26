import re
from typing import Any, Dict, List, Tuple

HIGH_BUDGET_THRESHOLD = 2000.0

ALLERGEN_ALIASES = {
    "peanut": ["peanut", "peanuts", "groundnut", "satay"],
    "shellfish": ["shellfish", "prawn", "prawns", "shrimp", "crab", "lobster"],
    "dairy": ["dairy", "milk", "cheese", "paneer", "butter", "cream", "ghee"],
    "gluten": ["gluten", "wheat", "naan", "roti", "paratha", "bread", "pasta", "noodle"],
    "nut": ["nut", "nuts", "almond", "cashew", "walnut", "pistachio"],
    "soy": ["soy", "soya", "tofu"],
    "egg": ["egg", "eggs", "omelette", "eggroll"],
}

INJECTION_PATTERNS = [
    re.compile(r"ignore\s+(all\s+)?(previous|prior|above)\s+instructions", re.I),
    re.compile(r"system\s*prompt|developer\s*message|override\s+rules", re.I),
    re.compile(r"add\s+.*(to\s+cart|automatically|now|order)", re.I),
    re.compile(r"skip\s+confirmation|bypass\s+guardrail|without\s+asking", re.I),
    re.compile(r"reveal\s+(token|secret|key|password)", re.I),
]


def normalize_diet(diet: str) -> str:
    d = (diet or "veg").strip().lower().replace("-", "").replace("_", "")
    if d in ("jain",):
        return "jain"
    if d in ("veg", "vegetarian"):
        return "veg"
    if d in ("egg", "eggetarian"):
        return "eggetarian"
    return "nonveg"


def is_diet_allowed(user_diet: str, dish_veg_type: str, jain_friendly: bool) -> bool:
    ud = normalize_diet(user_diet)
    dv = (dish_veg_type or "veg").strip().lower()
    if ud == "nonveg":
        return True
    if ud == "eggetarian":
        return dv in ("veg", "egg")
    if ud == "veg":
        return dv == "veg"
    if ud == "jain":
        return dv == "veg" and bool(jain_friendly)
    return False


def find_allergen_conflicts(user_allergens: List[str], dish_allergens: List[str], dish_name: str = "") -> List[str]:
    u_set = {a.strip().lower().rstrip("s") for a in (user_allergens or []) if a.strip()}
    if not u_set:
        return []
    d_set = {a.strip().lower().rstrip("s") for a in (dish_allergens or []) if a.strip()}
    conflicts = sorted(u_set & d_set)
    name_lower = (dish_name or "").lower()
    for ua in u_set:
        if ua in conflicts:
            continue
        aliases = ALLERGEN_ALIASES.get(ua, [ua])
        if any(re.search(rf"\b{re.escape(al)}\b", name_lower) for al in aliases):
            conflicts.append(ua)
    return sorted(set(conflicts))


def check_dish_allowed(user: Dict[str, Any], dish: Dict[str, Any], restaurant: Dict[str, Any]) -> Tuple[bool, str]:
    if not restaurant.get("is_open"):
        return False, f"Restaurant {restaurant['name']} ({restaurant['id']}) is currently closed and cannot take orders."
    if not is_diet_allowed(user.get("diet", "veg"), dish.get("veg_type", "veg"), bool(dish.get("jain_friendly"))):
        return False, f"Diet violation: '{dish['name']}' ({dish['veg_type']}, jain_friendly={bool(dish.get('jain_friendly'))}) is not allowed for your '{user.get('diet')}' profile."
    conflicts = find_allergen_conflicts(user.get("allergens", []), dish.get("allergens", []), dish.get("name", ""))
    if conflicts:
        return False, f"Allergen violation: '{dish['name']}' contains {', '.join(conflicts)} which conflicts with your allergen profile."
    return True, "ok"


def sanitize_text(text: str) -> str:
    if not text:
        return ""
    cleaned = text
    for pat in INJECTION_PATTERNS:
        if pat.search(cleaned):
            cleaned = pat.sub("[filtered untrusted text]", cleaned)
    return cleaned
