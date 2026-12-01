"""
backend_api/services/cost_final_rule.py — CrashLens FINAL cost rule.

Implements Section 4.3.3 of the graduation report exactly. This is the ONLY
formula that determines displayCostSar/displayCostSource from this point on
(see cost_estimation_services.py's _resolve_display_final). Labor cost only;
spare parts are out of scope.

    C = 100 x sum_over_lines(H) x F_vehicle x F_paint

Rules (full text in the report, Section 4.3.3):
  - One line per part: the highest-hour damage on that part wins; the same
    physical part seen in several photos is charged once.
  - Lamp and flat tire: fixed hours, each detection charged separately, never
    grouped with another lamp/tire.
  - Glass: the assigned glass part's hours, or the average of two candidates
    when their masks overlap >= 0.60 (resolved upstream, before this module
    ever sees the detection — see part_association_service.py's
    GLASS_SAME_SPOT_OVERLAP).
  - Shared-class positions (L/R doors; front fender vs rear quarter panel):
    averaged when their table hours differ — already correctly baked into
    services/cost_v2/tables.py's "door"/"fender_merged"/"rear_quarter" rows,
    reused here unchanged.
  - Unassigned damage: excluded from cost, flagged for review (handled by the
    caller — this module never sees an unassigned detection).
  - NO severity factor anywhere. Severity is classification-only — carried on
    each line purely so the admin view/report can still show it.

Deliberately superseded, kept in the repo for audit/reference only — NOT used
for displayCostSar anymore (see cost_estimation_services.py for the full
comparison that led to this module):
  - the original v1 formula (cost_estimation_services.py's build_line_items):
    bills every distinct damage detection on a part as its own separate line
    instead of keeping only the highest-hour one, and never averages the
    generic "fender" class against rear-quarter-panel hours.
  - services/cost_v2/ (engine.py / tables.py / run_offline.py): gets the
    one-line-per-part rule and the shared-class averaging right, but applies
    a severity factor the spec forbids and has no vehicle/paint factor at
    all. This module reuses cost_v2's hours table (tables.TABLES["A_100"])
    and its damage-to-panel identity mapping (run_offline.map_detection)
    unchanged — neither of those two pieces was wrong, only engine.py's
    pricing formula itself was.

Pure function: no Firestore, no network, no model calls.
"""
from services.cost_v2.tables import TABLES, SEV_ORDER

__all__ = ["estimate", "CostFinalError", "RATE_SAR"]

RATE_SAR = 100.0


class CostFinalError(ValueError):
    """Unknown table_key/damage — raised instead of silently pricing as 0."""


def estimate(detections, case_factor: float = 1.0) -> dict:
    """
    detections: [{panel_id, table_key, damage, severity?}, ...] — the same
    shape services/cost_v2/run_offline.map_detection() already produces.
    case_factor: F_vehicle x F_paint for this case (a single combined scalar
    — the formula only ever needs their product, never the two separately).

    One line per panel_id; the damage with the highest hours on that panel
    wins (ties keep whichever was seen first) — Section 4.3.3 rule 1.
    Severity, when present, is carried through per line for DISPLAY only
    (panel severity = max among its merged detections) — it never multiplies
    price; case_factor is the only multiplier in the formula.

    Returns {lines, hours, cost_sar, rate, case_factor}. `lines` items:
    {panel_id, table_key, damage, damages, hours, severity, line_sar}.
    """
    hours_table = TABLES["A_100"]["hours"]
    groups: dict = {}
    panel_damages: dict = {}

    for d in detections:
        table_key, damage = d["table_key"], d["damage"]
        if table_key not in hours_table:
            raise CostFinalError(f"Unknown table_key {table_key!r}")
        if damage not in hours_table[table_key]:
            raise CostFinalError(
                f"Unknown damage {damage!r} for table_key {table_key!r}"
            )
        h = hours_table[table_key][damage]
        sev = d.get("severity")

        seen = panel_damages.setdefault(d["panel_id"], [])
        if damage not in seen:
            seen.append(damage)

        g = groups.get(d["panel_id"])
        if g is None:
            groups[d["panel_id"]] = dict(
                panel_id=d["panel_id"], table_key=table_key, damage=damage,
                hours=h, severity=sev,
            )
        else:
            if h > g["hours"]:  # rule 1: keep the strictly-higher-hour damage
                g.update(table_key=table_key, damage=damage, hours=h)
            if sev is not None and (
                g["severity"] is None
                or SEV_ORDER.get(sev, -1) > SEV_ORDER.get(g["severity"], -1)
            ):
                g["severity"] = sev  # panel severity = max, for display only

    lines = []
    for g in groups.values():
        line_sar = round(g["hours"] * RATE_SAR * case_factor, 2)
        lines.append(dict(
            g, damages=panel_damages.get(g["panel_id"], [g["damage"]]),
            line_sar=line_sar,
        ))

    hours_total = sum(l["hours"] for l in lines)
    cost_sar = round(RATE_SAR * hours_total * case_factor, 2)
    return dict(
        lines=lines,
        hours=round(hours_total, 4),
        cost_sar=cost_sar,
        rate=RATE_SAR,
        case_factor=case_factor,
    )
