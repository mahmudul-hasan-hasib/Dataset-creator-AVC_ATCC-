"""Validation and migration of extraction settings (ranges are shown in the UI too)."""
from __future__ import annotations

from typing import Any, Dict, Tuple

# key: (type, min, max)
NUMERIC_RULES: Dict[str, Tuple[type, float, float]] = {
    "confidence": (float, 0.01, 1.0),
    "blur_threshold": (float, 0, 10000),
    "frame_step": (int, 1, 10000),
    "min_vehicle_count": (int, 1, 100),
    "cooldown_gap": (int, 0, 100000),
    "rare_class_cooldown_gap": (int, 0, 100000),
    "dedup_threshold": (int, 0, 64),
    "dedup_window": (int, 1, 1000),
    "low_conf_min": (float, 0.01, 1.0),
    "low_conf_max": (float, 0.01, 1.0),
    "start_frame": (int, 0, 10**9),
    "split_train": (float, 0, 1),
    "split_valid": (float, 0, 1),
    "split_test": (float, 0, 1),
}
HASH_BITS = 64


class SettingsError(ValueError):
    pass


def migrate_dedup_threshold(value: Any) -> Any:
    """Old configs stored a 0-1 similarity (0.92); convert it to a Hamming distance (5)."""
    try:
        v = float(value)
    except (TypeError, ValueError):
        return value
    return int(round((1.0 - v) * HASH_BITS)) if 0.0 < v < 1.0 else value


def validate_settings(values: Dict[str, Any]) -> Dict[str, Any]:
    """Return a coerced copy; raise SettingsError listing every invalid field."""
    out = dict(values)
    errors = []
    if "dedup_threshold" in out:
        out["dedup_threshold"] = migrate_dedup_threshold(out["dedup_threshold"])
    for key, (kind, low, high) in NUMERIC_RULES.items():
        if out.get(key) is None:
            continue
        try:
            number = float(out[key])
        except (TypeError, ValueError):
            errors.append(f"{key} must be a number")
            continue
        if kind is int and number != int(number):
            errors.append(f"{key} must be a whole number")
        elif not low <= number <= high:
            errors.append(f"{key} must be between {low:g} and {high:g}")
        else:
            out[key] = kind(number)
    low, high = out.get("low_conf_min"), out.get("low_conf_max")
    if not errors and low is not None and high is not None and low > high:
        errors.append("low_conf_min must not be greater than low_conf_max")
    splits = [out.get(f"split_{name}") for name in ("train", "valid", "test")]
    if not errors and None not in splits and sum(splits) <= 0:
        errors.append("at least one of split_train, split_valid and split_test must be above 0")
    caps = out.get("per_class_caps")
    if caps is not None:
        if not isinstance(caps, dict):
            errors.append("per_class_caps must be an object")
        else:
            clean = {}
            for name, value in caps.items():
                try:
                    clean[str(name)] = int(value or 0)
                    if clean[str(name)] < 0:
                        raise ValueError
                except (TypeError, ValueError):
                    errors.append(f"cap for {name} must be a whole number of 0 or more")
            out["per_class_caps"] = clean
    if errors:
        raise SettingsError("; ".join(errors))
    return out
