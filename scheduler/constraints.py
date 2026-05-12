"""
Hard and soft scheduling rules, employee targets, and preference encoding.
All comments in English; employee identifiers match Excel sheet names.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import IntEnum
from typing import Dict, List, Mapping, Optional, Tuple


class CellPref(IntEnum):
    """Availability / preference for a shift slot on a given date."""

    FORBIDDEN = 0  # X — cannot assign
    POSSIBLE = 1  # - — allowed, discouraged in objective
    PREFERRED = 2  # V — allowed, no extra penalty


@dataclass(frozen=True)
class EmployeeTarget:
    """Monthly shift targets for soft optimization."""

    min_shifts: int
    max_shifts: int
    ideal: int


# Default targets (sheet name -> config). Extend for additional employees.
DEFAULT_EMPLOYEE_TARGETS: Dict[str, EmployeeTarget] = {
    "Lior": EmployeeTarget(14, 16, 15),
    "Doron": EmployeeTarget(14, 16, 15),
    "Amit": EmployeeTarget(12, 14, 13),
    "Shaked": EmployeeTarget(7, 9, 8),
    "Amir": EmployeeTarget(7, 9, 8),
}


def parse_cell(value: object) -> CellPref:
    """Map Excel cell content to CellPref."""
    if value is None:
        return CellPref.PREFERRED
    s = str(value).strip().upper()
    if s in ("X", "NO", "N/A", "NA"):
        return CellPref.FORBIDDEN
    if s in ("-", "MAYBE", "POSSIBLE"):
        return CellPref.POSSIBLE
    if s in ("V", "Y", "YES", "OK", "PREFERRED", ""):
        return CellPref.PREFERRED
    if s.startswith("X"):
        return CellPref.FORBIDDEN
    return CellPref.PREFERRED


# --- Soft objective weights (CP-SAT integer linear objective; larger = higher priority tier) ---

# Tier 1: stay near ideal / inside [min, max]
WEIGHT_BELOW_MIN = 50_000
WEIGHT_ABOVE_MAX = 50_000
WEIGHT_DEVIATION_IDEAL = 5_000

# Tier 2: prefer V over -
WEIGHT_UNPREFERRED_SLOT = 800

# Tier 3: ideal pattern Morning(d) -> Night(d+1) -> off d+2,d+3
WEIGHT_IDEAL_PATTERN_BONUS = -400  # negative => reward (minimize objective)

# Tier 4: balance morning vs night counts per employee
WEIGHT_MN_IMBALANCE = 120


def targets_for_employees(names: List[str]) -> Dict[str, EmployeeTarget]:
    """Return target map for all sheet names; unknown names get remainder-like defaults."""
    out: Dict[str, EmployeeTarget] = {}
    for n in names:
        if n in DEFAULT_EMPLOYEE_TARGETS:
            out[n] = DEFAULT_EMPLOYEE_TARGETS[n]
        else:
            out[n] = EmployeeTarget(10, 14, 12)
    return out


def day_level_feasibility_check(
    num_days: int,
    employees: List[str],
    morning_ok: List[List[bool]],
    night_ok: List[List[bool]],
) -> List[str]:
    """
    Necessary conditions: each day needs at least one eligible morning and one night worker.
    Returns human-readable problem lines (empty if this check passes).
    """
    issues: List[str] = []
    for d in range(num_days):
        m_count = sum(1 for e in range(len(employees)) if morning_ok[d][e])
        n_count = sum(1 for e in range(len(employees)) if night_ok[d][e])
        if m_count == 0:
            issues.append(f"Day index {d + 1}: no employee available for morning (all X).")
        if n_count == 0:
            issues.append(f"Day index {d + 1}: no employee available for night (all X).")
        if m_count == 1 and n_count == 1:
            em = next(i for i in range(len(employees)) if morning_ok[d][i])
            en = next(i for i in range(len(employees)) if night_ok[d][i])
            if em == en:
                issues.append(
                    f"Day index {d + 1}: only one eligible employee overlaps morning and night; "
                    "cannot fill both shifts without violating no double-shift."
                )
    return issues
