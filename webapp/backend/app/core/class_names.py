"""Class-name matching between user input / saved settings and the loaded model.

The model's own ``names`` are the only source of truth for the class list. A
requested name is matched to them in two passes:

1. spelling: case, spaces, "-" and "_" are ignored ("Micro Bus" == "MICRO_BUS" == "Microbus");
2. alias groups: only when pass 1 finds nothing ("Motorbike" -> "MOTORCYCLE").
"""
from __future__ import annotations

import re
from typing import Any, Dict, Iterable, List, Mapping, Optional, Sequence, Set, Tuple

ALIAS_GROUPS: List[Set[str]] = [
    {"heavytruck"},
    {"mediumtruck", "truck"},
    {"smalltruck", "minitruck"},
    {"largebus", "bigbus", "bus"},
    {"minibus", "smallbus", "minibuscoaster", "coaster"},
    {"microbus"},
    {"utility", "pickup", "van", "tempo", "leguna", "pickup4wheeler"},
    {"car", "privatecar", "sedancar", "privatecarsedancar"},
    {"autorickshaw", "cng", "auto", "threewheeler", "threewheel", "tempucngauto"},
    {"motorcycle", "motorbike", "bike"},
    {"bicycle", "cycle", "byvle", "bycle"},
    {"cyclerickshaw", "rickshaw", "rickshawvan"},
    {"cart", "pushcart"},
]


def class_key(name: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(name).lower())


def class_match_tokens(name: Any) -> Set[str]:
    """Every spelling key considered equivalent to ``name``."""
    key = class_key(name)
    tokens = {key} if key else set()
    for group in ALIAS_GROUPS:
        if key in group:
            tokens |= group
    return tokens


def resolve_class(name: Any, model_names: Iterable[str]) -> List[str]:
    """Model class names that ``name`` refers to (exact spelling wins over aliases)."""
    names = list(model_names)
    key = class_key(name)
    exact = [n for n in names if class_key(n) == key]
    if exact:
        return exact
    tokens = class_match_tokens(name)
    return [n for n in names if class_key(n) in tokens]


def resolve_selected(selected: Optional[Sequence[str]], model_names: Iterable[str]) -> Tuple[Optional[Set[str]], List[str]]:
    """Return (matching model names, names that matched nothing).

    ``None``/empty means "no filter" and gives ``(None, [])``.
    """
    wanted = [s for s in (selected or []) if str(s).strip()]
    if not wanted:
        return None, []
    names = list(model_names)
    matched: Set[str] = set()
    unknown: List[str] = []
    for item in wanted:
        hits = resolve_class(item, names)
        if hits:
            matched.update(hits)
        else:
            unknown.append(str(item))
    return matched, unknown


def resolve_caps(caps: Optional[Mapping[str, Any]], model_names: Iterable[str]) -> Dict[str, int]:
    """Per-class caps keyed by model name. 0, blank and invalid values mean "no cap"."""
    names = list(model_names)
    out: Dict[str, int] = {}
    for name, value in (caps or {}).items():
        try:
            cap = int(value)
        except (TypeError, ValueError):
            continue
        if cap > 0:
            for hit in resolve_class(name, names):
                out[hit] = cap
    return out
