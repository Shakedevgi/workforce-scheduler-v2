"""
Read per-employee constraint sheets and write Schedule / Stats sheets (openpyxl).
"""

from __future__ import annotations

import calendar
from dataclasses import dataclass
from datetime import date, datetime
from typing import Dict, List, Optional, Sequence, Tuple

from openpyxl import load_workbook
from openpyxl.styles import Font, PatternFill
from constraints import CellPref, parse_cell

YELLOW = PatternFill(start_color="FFFF00", end_color="FFFF00", fill_type="solid")
HEADER_FONT = Font(bold=True)


@dataclass
class LoadedConstraints:
    year: int
    month: int
    days: List[date]
    employees: List[str]
    # preference matrices: days x employees
    morning_pref: List[List[CellPref]]
    night_pref: List[List[CellPref]]
    workbook_path: str


def _normalize_header(cell: object) -> str:
    return str(cell or "").strip().lower()


def _find_column_row(ws) -> Tuple[int, Dict[str, int]]:
    """Return (header_row_index_1based, name->col_index_1based)."""
    for row_idx in range(1, min(30, ws.max_row + 1)):
        mapping: Dict[str, int] = {}
        for col_idx in range(1, ws.max_column + 1):
            key = _normalize_header(ws.cell(row=row_idx, column=col_idx).value)
            if key in ("date", "day", "morning", "night", "notes"):
                mapping[key] = col_idx
        if "date" in mapping and "morning" in mapping and "night" in mapping:
            return row_idx, mapping
    raise ValueError(
        f"Sheet '{ws.title}': could not find header row with Date, Morning, Night columns."
    )


def _parse_date(val: object, year: int, month: int) -> Optional[date]:
    if val is None:
        return None
    if isinstance(val, datetime):
        return val.date()
    if isinstance(val, date):
        return val
    s = str(val).strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%m/%d/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    raise ValueError(f"Unrecognized date cell value: {val!r}")


def load_constraints(path: str, year: int, month: int) -> LoadedConstraints:
    wb = load_workbook(path, read_only=False, data_only=True)
    sheet_names = [n for n in wb.sheetnames if n not in ("Schedule", "Stats")]
    if not sheet_names:
        raise ValueError("No employee sheets found (excluding Schedule/Stats).")

    employees = list(sheet_names)
    _, last_day = calendar.monthrange(year, month)
    expected_days = [date(year, month, d) for d in range(1, last_day + 1)]

    num_days = len(expected_days)
    num_emp = len(employees)
    morning_pref = [
        [CellPref.PREFERRED for _ in range(num_emp)] for _ in range(num_days)
    ]
    night_pref = [
        [CellPref.PREFERRED for _ in range(num_emp)] for _ in range(num_days)
    ]

    date_to_idx: Dict[date, int] = {d: i for i, d in enumerate(expected_days)}

    for ei, emp in enumerate(employees):
        ws = wb[emp]
        header_row, cols = _find_column_row(ws)
        c_date = cols["date"]
        c_m = cols["morning"]
        c_n = cols["night"]

        row_dates: Dict[date, int] = {}
        for r in range(header_row + 1, ws.max_row + 1):
            raw_d = ws.cell(row=r, column=c_date).value
            d = _parse_date(raw_d, year, month)
            if d is None:
                continue
            if d not in date_to_idx:
                continue
            row_dates[d] = r

        for d in expected_days:
            di = date_to_idx[d]
            if d not in row_dates:
                raise ValueError(f"Sheet '{emp}': missing row for date {d.isoformat()}.")
            r = row_dates[d]
            morning_pref[di][ei] = parse_cell(ws.cell(row=r, column=c_m).value)
            night_pref[di][ei] = parse_cell(ws.cell(row=r, column=c_n).value)

    wb.close()

    return LoadedConstraints(
        year=year,
        month=month,
        days=expected_days,
        employees=employees,
        morning_pref=morning_pref,
        night_pref=night_pref,
        workbook_path=path,
    )


def write_schedule_and_stats(
    path: str,
    days: Sequence[date],
    day_names: Sequence[str],
    morning_assign: Sequence[str],
    night_assign: Sequence[str],
    warnings: Sequence[str],
    stats_rows: Sequence[Tuple[str, int, int, int, str, str]],
) -> None:
    """Append or replace Schedule and Stats sheets; highlight warning rows in yellow."""
    wb = load_workbook(path)
    for name in ("Schedule", "Stats"):
        if name in wb.sheetnames:
            del wb[name]

    ws_s = wb.create_sheet("Schedule", 0)
    headers = ["Date", "Day", "Morning", "Night", "Notes/Warnings"]
    for c, h in enumerate(headers, start=1):
        cell = ws_s.cell(row=1, column=c, value=h)
        cell.font = HEADER_FONT

    for i, d in enumerate(days):
        row = i + 2
        ws_s.cell(row=row, column=1, value=d.isoformat())
        ws_s.cell(row=row, column=2, value=day_names[i])
        ws_s.cell(row=row, column=3, value=morning_assign[i])
        ws_s.cell(row=row, column=4, value=night_assign[i])
        w = warnings[i] if i < len(warnings) else ""
        ws_s.cell(row=row, column=5, value=w)
        if w:
            for col in range(1, 6):
                ws_s.cell(row=row, column=col).fill = YELLOW

    ws_t = wb.create_sheet("Stats")
    th = ["Employee", "Morning shifts", "Night shifts", "Total", "Target", "Status"]
    for c, h in enumerate(th, start=1):
        cell = ws_t.cell(row=1, column=c, value=h)
        cell.font = HEADER_FONT
    for r, row in enumerate(stats_rows, start=2):
        for c, val in enumerate(row, start=1):
            cell = ws_t.cell(row=r, column=c, value=val)
            status = row[5] if len(row) > 5 else ""
            if isinstance(status, str) and status != "OK":
                cell.fill = YELLOW

    wb.save(path)
    wb.close()
