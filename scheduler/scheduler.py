#!/usr/bin/env python3
"""
CLI entry: load Excel constraints, run CP-SAT solver, write Schedule + Stats sheets.
"""

from __future__ import annotations

import argparse
import calendar
import sys
from pathlib import Path
from typing import List, Tuple

# Allow running as `python scheduler.py` from this directory.
_ROOT = Path(__file__).resolve().parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from constraints import CellPref, EmployeeTarget, targets_for_employees
from excel_io import load_constraints, write_schedule_and_stats
from solver import SolveResult, build_and_solve


def _weekday_name(d) -> str:
    return calendar.day_name[d.weekday()]


def _warnings_for_solution(
    loaded,
    morning: List[str],
    night: List[str],
    targets: dict,
) -> List[str]:
    """Per-day Notes/Warnings for soft-constraint visibility (yellow in Excel)."""
    employees = loaded.employees
    idx = {n: i for i, n in enumerate(employees)}
    out: List[str] = []
    for d in range(len(loaded.days)):
        bits: List[str] = []
        me, ne = morning[d], night[d]
        if loaded.morning_pref[d][idx[me]] == CellPref.POSSIBLE:
            bits.append(f"Morning '{me}' on non-preferred (-) day")
        if loaded.night_pref[d][idx[ne]] == CellPref.POSSIBLE:
            bits.append(f"Night '{ne}' on non-preferred (-) day")
        out.append("; ".join(bits))
    return out


def _stats_rows(
    employees: List[str],
    targets: dict,
    morning: List[str],
    night: List[str],
) -> Tuple[List[Tuple], List[str]]:
    rows = []
    issues: List[str] = []
    m_tot = {e: 0 for e in employees}
    n_tot = {e: 0 for e in employees}
    for me, ne in zip(morning, night):
        m_tot[me] += 1
        n_tot[ne] += 1
    for e in employees:
        tg: EmployeeTarget = targets[e]
        mc, nc = m_tot[e], n_tot[e]
        tot = mc + nc
        tgt_str = f"{tg.min_shifts}-{tg.max_shifts} (ideal {tg.ideal})"
        problems: List[str] = []
        if tot < tg.min_shifts or tot > tg.max_shifts:
            problems.append("outside shift band")
            issues.append(f"{e}: total shifts {tot} vs target band [{tg.min_shifts},{tg.max_shifts}]")
        if abs(mc - nc) >= 4:
            problems.append("uneven M/N")
            issues.append(f"{e}: morning/night imbalance |M-N|={abs(mc - nc)}")
        status = "OK" if not problems else "; ".join(problems)
        rows.append((e, mc, nc, tot, tgt_str, status))
    return rows, issues


def main(argv: List[str] | None = None) -> int:
    p = argparse.ArgumentParser(description="24/7 monthly shift scheduler (CP-SAT + Excel).")
    p.add_argument("--file", required=True, help="Path to constraints_MONTH_YEAR.xlsx")
    p.add_argument("--month", type=int, required=True, help="Month number 1-12")
    p.add_argument("--year", type=int, required=True, help="Four-digit year")
    p.add_argument(
        "--time-limit",
        type=float,
        default=25.0,
        help="CP-SAT time limit in seconds (default: 25)",
    )
    p.add_argument(
        "--explain",
        action="store_true",
        help="Print soft-constraint rationale after solving",
    )
    args = p.parse_args(argv)

    path = Path(args.file).expanduser().resolve()
    if not path.is_file():
        print(f"File not found: {path}", file=sys.stderr)
        return 2

    try:
        loaded = load_constraints(str(path), args.year, args.month)
    except Exception as ex:
        print(f"Failed to read Excel: {ex}", file=sys.stderr)
        return 2

    targets = targets_for_employees(loaded.employees)
    days = len(loaded.days)

    result: SolveResult = build_and_solve(
        days=days,
        employees=loaded.employees,
        morning_pref=loaded.morning_pref,
        night_pref=loaded.night_pref,
        targets=targets,
        time_limit_s=args.time_limit,
        explain=args.explain,
    )

    if not result.feasible:
        print(f"No feasible solution ({result.status_name}).")
        for line in result.diagnostics:
            print(f"  - {line}")
        return 1

    print(f"Solved ({result.status_name}). Objective value (soft cost): {result.objective}")

    morning = result.morning
    night = result.night
    warnings = _warnings_for_solution(loaded, morning, night, targets)
    # Merge row soft warnings with any global stats issues repeated on last row only — keep row-level clean.
    stats_rows, stat_issues = _stats_rows(loaded.employees, targets, morning, night)
    if stat_issues:
        print("Soft-constraint notes (see Stats sheet):")
        for s in stat_issues:
            print(f"  * {s}")

    day_names = [_weekday_name(d) for d in loaded.days]
    write_schedule_and_stats(
        str(path),
        loaded.days,
        day_names,
        morning,
        night,
        warnings,
        stats_rows,
    )
    print(f"Updated workbook with sheets 'Schedule' and 'Stats': {path}")

    if args.explain:
        for line in result.explain_lines:
            print(line)

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
