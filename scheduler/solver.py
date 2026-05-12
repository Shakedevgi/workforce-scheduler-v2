"""
OR-Tools CP-SAT model for monthly 24/7 two-shift scheduling.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

from ortools.sat.python import cp_model

from constraints import (
    WEIGHT_ABOVE_MAX,
    WEIGHT_BELOW_MIN,
    WEIGHT_DEVIATION_IDEAL,
    WEIGHT_IDEAL_PATTERN_BONUS,
    WEIGHT_MN_IMBALANCE,
    WEIGHT_UNPREFERRED_SLOT,
    CellPref,
    EmployeeTarget,
    day_level_feasibility_check,
    targets_for_employees,
)


@dataclass
class SolveResult:
    feasible: bool
    status_name: str
    morning: List[str] = field(default_factory=list)
    night: List[str] = field(default_factory=list)
    objective: Optional[int] = None
    diagnostics: List[str] = field(default_factory=list)
    explain_lines: List[str] = field(default_factory=list)


def _morning_night_allowed(
    morning_pref: List[List[CellPref]],
    night_pref: List[List[CellPref]],
) -> Tuple[List[List[bool]], List[List[bool]]]:
    d = len(morning_pref)
    e = len(morning_pref[0]) if d else 0
    m_ok = [[morning_pref[di][ei] != CellPref.FORBIDDEN for ei in range(e)] for di in range(d)]
    n_ok = [[night_pref[di][ei] != CellPref.FORBIDDEN for ei in range(e)] for di in range(d)]
    return m_ok, n_ok


def build_and_solve(
    days: int,
    employees: List[str],
    morning_pref: List[List[CellPref]],
    night_pref: List[List[CellPref]],
    targets: Dict[str, EmployeeTarget],
    time_limit_s: float = 25.0,
    explain: bool = False,
) -> SolveResult:
    e_count = len(employees)
    if days == 0 or e_count == 0:
        return SolveResult(False, "INVALID", diagnostics=["No days or no employees."])

    m_ok, n_ok = _morning_night_allowed(morning_pref, night_pref)
    diag = day_level_feasibility_check(days, employees, m_ok, n_ok)

    model = cp_model.CpModel()
    m: Dict[Tuple[int, int], cp_model.IntVar] = {}
    n: Dict[Tuple[int, int], cp_model.IntVar] = {}
    w: Dict[Tuple[int, int], cp_model.IntVar] = {}

    for d in range(days):
        for ei in range(e_count):
            m[d, ei] = model.NewBoolVar(f"m_{d}_{ei}")
            n[d, ei] = model.NewBoolVar(f"n_{d}_{ei}")
            w[d, ei] = model.NewBoolVar(f"w_{d}_{ei}")
            model.Add(w[d, ei] == m[d, ei] + n[d, ei])

    # Exactly one morning and one night per day; different people (no double shift).
    for d in range(days):
        model.Add(sum(m[d, ei] for ei in range(e_count)) == 1)
        model.Add(sum(n[d, ei] for ei in range(e_count)) == 1)
        for ei in range(e_count):
            model.Add(m[d, ei] + n[d, ei] <= 1)

    # Availability (hard).
    for d in range(days):
        for ei in range(e_count):
            if not m_ok[d][ei]:
                model.Add(m[d, ei] == 0)
            if not n_ok[d][ei]:
                model.Add(n[d, ei] == 0)

    # Turnaround: night on d then morning on d+1 forbidden (< 12h).
    for d in range(days - 1):
        for ei in range(e_count):
            model.Add(n[d, ei] + m[d + 1, ei] <= 1)

    # At most 6 workdays in any sliding window of 7 days.
    for ei in range(e_count):
        for start in range(0, days - 6):
            model.Add(
                sum(w[start + k, ei] for k in range(7)) <= 6
            )

    # No 3+ consecutive nights or mornings.
    for ei in range(e_count):
        for start in range(0, days - 2):
            model.Add(n[start, ei] + n[start + 1, ei] + n[start + 2, ei] <= 2)
            model.Add(m[start, ei] + m[start + 1, ei] + m[start + 2, ei] <= 2)

    # --- Soft objective (single scalarized minimize) ---
    obj_terms: List[cp_model.LinearExpr] = []

    targ_list = [targets[employees[ei]] for ei in range(e_count)]

    total: List[cp_model.IntVar] = []
    pen_below: List[cp_model.IntVar] = []
    pen_above: List[cp_model.IntVar] = []
    idev_p: List[cp_model.IntVar] = []
    idev_n: List[cp_model.IntVar] = []

    for ei in range(e_count):
        t = model.NewIntVar(0, days * 2, f"total_{ei}")
        model.Add(t == sum(w[d, ei] for d in range(days)))
        total.append(t)
        pb = model.NewIntVar(0, days * 2, f"pen_below_{ei}")
        pa = model.NewIntVar(0, days * 2, f"pen_above_{ei}")
        ip = model.NewIntVar(0, days * 2, f"idev_p_{ei}")
        in_ = model.NewIntVar(0, days * 2, f"idev_n_{ei}")
        tg = targ_list[ei]
        model.Add(pb >= tg.min_shifts - t)
        model.Add(pa >= t - tg.max_shifts)
        model.Add(ip >= t - tg.ideal)
        model.Add(in_ >= tg.ideal - t)
        pen_below.append(pb)
        pen_above.append(pa)
        idev_p.append(ip)
        idev_n.append(in_)
        obj_terms.append(WEIGHT_BELOW_MIN * pb)
        obj_terms.append(WEIGHT_ABOVE_MAX * pa)
        obj_terms.append(WEIGHT_DEVIATION_IDEAL * (ip + in_))

    # Unpreferred (-) slots.
    for d in range(days):
        for ei in range(e_count):
            if morning_pref[d][ei] == CellPref.POSSIBLE:
                obj_terms.append(WEIGHT_UNPREFERRED_SLOT * m[d, ei])
            if night_pref[d][ei] == CellPref.POSSIBLE:
                obj_terms.append(WEIGHT_UNPREFERRED_SLOT * n[d, ei])

    # Ideal pattern: M(d), N(d+1), off on d+2 and d+3.
    for ei in range(e_count):
        for d in range(0, days - 3):
            pat = model.NewBoolVar(f"pat_{d}_{ei}")
            model.Add(pat <= m[d, ei])
            model.Add(pat <= n[d + 1, ei])
            model.Add(pat >= m[d, ei] + n[d + 1, ei] - 1)
            model.Add(pat + w[d + 2, ei] <= 1)
            model.Add(pat + w[d + 3, ei] <= 1)
            obj_terms.append(WEIGHT_IDEAL_PATTERN_BONUS * pat)

    # Morning/night balance per employee.
    for ei in range(e_count):
        sm = model.NewIntVar(0, days, f"sum_m_{ei}")
        sn = model.NewIntVar(0, days, f"sum_n_{ei}")
        model.Add(sm == sum(m[d, ei] for d in range(days)))
        model.Add(sn == sum(n[d, ei] for d in range(days)))
        diff_p = model.NewIntVar(0, days, f"mn_diff_p_{ei}")
        diff_n = model.NewIntVar(0, days, f"mn_diff_n_{ei}")
        model.Add(diff_p >= sm - sn)
        model.Add(diff_n >= sn - sm)
        obj_terms.append(WEIGHT_MN_IMBALANCE * (diff_p + diff_n))

    model.Minimize(sum(obj_terms))

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    solver.parameters.num_search_workers = 8

    status = solver.Solve(model)
    status_name = solver.StatusName(status)

    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return SolveResult(
            feasible=False,
            status_name=status_name,
            diagnostics=diag
            + [
                "CP-SAT reported infeasibility or no solution within the time limit. "
                "Even when daily availability looks fine, rest rules (consecutive days, "
                "night/morning streaks, turnaround) can still make the month impossible."
            ],
        )

    morning_names: List[str] = []
    night_names: List[str] = []
    for d in range(days):
        me = next(employees[ei] for ei in range(e_count) if solver.Value(m[d, ei]) == 1)
        ne = next(employees[ei] for ei in range(e_count) if solver.Value(n[d, ei]) == 1)
        morning_names.append(me)
        night_names.append(ne)

    objective_val = int(solver.ObjectiveValue()) if solver.ObjectiveValue() is not None else None

    explain_lines: List[str] = []
    if explain:
        explain_lines = _build_explain(
            days,
            employees,
            morning_names,
            night_names,
            morning_pref,
            night_pref,
            targ_list,
        )

    return SolveResult(
        feasible=True,
        status_name=status_name,
        morning=morning_names,
        night=night_names,
        objective=objective_val,
        diagnostics=diag,
        explain_lines=explain_lines,
    )


def _build_explain(
    days: int,
    employees: List[str],
    morning: Sequence[str],
    night: Sequence[str],
    morning_pref: List[List[CellPref]],
    night_pref: List[List[CellPref]],
    targ_list: Sequence[EmployeeTarget],
) -> List[str]:
    """Post-hoc textual rationale from the solved assignment (soft-score components)."""
    e_idx = {name: i for i, name in enumerate(employees)}
    lines: List[str] = []
    m_count = {e: 0 for e in employees}
    n_count = {e: 0 for e in employees}
    for d in range(days):
        me, ne = morning[d], night[d]
        m_count[me] += 1
        n_count[ne] += 1
        ei_m, ei_n = e_idx[me], e_idx[ne]
        pm = morning_pref[d][ei_m]
        pn = night_pref[d][ei_n]
        parts = []
        if pm == CellPref.POSSIBLE:
            parts.append(f"morning on '-' for {me} (+{WEIGHT_UNPREFERRED_SLOT} soft)")
        if pn == CellPref.POSSIBLE:
            parts.append(f"night on '-' for {ne} (+{WEIGHT_UNPREFERRED_SLOT} soft)")
        # Pattern contribution (informative only for this day as start of pattern).
        if d + 3 < days:
            if (
                morning[d] == me
                and night[d + 1] == me
                and morning[d + 2] != me
                and night[d + 2] != me
                and morning[d + 3] != me
                and night[d + 3] != me
            ):
                parts.append(
                    f"ideal block for {me}: M→N then 2 off ({WEIGHT_IDEAL_PATTERN_BONUS} soft)"
                )
        note = "; ".join(parts) if parts else "no major soft penalties on this row"
        lines.append(f"Day {d + 1}: {me} (M), {ne} (N) — {note}")
    lines.append("--- month-end soft snapshot ---")
    for e in employees:
        ei = e_idx[e]
        tg = targ_list[ei]
        t = m_count[e] + n_count[e]
        below = max(0, tg.min_shifts - t)
        above = max(0, t - tg.max_shifts)
        dev = abs(t - tg.ideal)
        imb = abs(m_count[e] - n_count[e])
        lines.append(
            f"{e}: total={t} (M={m_count[e]}, N={n_count[e]}), target [{tg.min_shifts},{tg.max_shifts}] "
            f"ideal={tg.ideal}; below_min={below}, above_max={above}, |t-ideal|={dev}, |M-N|={imb}"
        )
    return lines
