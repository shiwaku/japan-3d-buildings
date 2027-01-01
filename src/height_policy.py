"""Height candidate selection for a single building, separate from evaluation samples."""

from dataclasses import dataclass
from math import isfinite

PRIORITY = ("plateau_lod1", "airborne", "survey_attribute", "storeys")


@dataclass(frozen=True)
class Candidate:
    method: str
    height_m: float | None
    source: str
    aligned: bool
    reuse_checked: bool
    flags: tuple[str, ...] = ()


@dataclass(frozen=True)
class Decision:
    status: str
    selected: Candidate | None
    rejected: tuple[tuple[str, str], ...]


def choose_height(candidates, *, footprint_ok, ground_ok):
    """Inputs must already refer to one footprint, with one edition per method.

    A verified ground is required for extrusion, not for retaining relative height.
    Generic geometry or footprint licensing problems block the entire footprint. A rejected
    candidate never contributes its height, even if another candidate is retained.
    """
    entries = {}
    for item in candidates:
        if item.method not in PRIORITY or item.method in entries:
            raise ValueError("Check method and reconcile competing editions first")
        entries[item.method] = item
    if footprint_ok is not True:
        return Decision("review", None, (("footprint", "ineligible"),))
    rejected = []
    chosen = None
    for method in PRIORITY:
        item = entries.get(method)
        if item is None or item.height_m is None:
            continue
        if (
            not isinstance(item.source, str)
            or not item.source.strip()
            or item.reuse_checked is not True
        ):
            rejected.append((method, "source_or_terms"))
        elif item.aligned is not True:
            rejected.append((method, "alignment"))
        elif not isfinite(item.height_m) or item.height_m <= 0:
            rejected.append((method, "invalid_height"))
        elif item.flags:
            rejected.extend((method, flag) for flag in item.flags)
        elif chosen is None:
            chosen = item
        else:
            rejected.append((method, "lower_priority"))
    if chosen is None:
        state = "review" if rejected else "height_missing"
    else:
        state = "solid_candidate" if ground_ok is True else "height_only"
    return Decision(state, chosen, tuple(rejected))
