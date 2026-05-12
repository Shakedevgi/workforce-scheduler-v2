# Work Schedule Optimizer

Python tool that builds a **monthly 24/7 schedule** with two shifts per calendar day (morning **06:00–18:00**, night **18:00–06:00**), **five roles** filled from per-person Excel availability, and a **Google OR-Tools CP-SAT** model that enforces legal rest and streak rules while optimizing soft goals (targets, “V” vs “-”, ideal M→N→off patterns, and morning/night balance).

You can run it from the **terminal (CLI)**, from a **local web UI** in the browser, or by double-clicking the **Mac launcher app** (no terminal commands needed for end users).

## Tech stack

| Piece | Role |
|--------|------|
| **Python 3.10+** | CLI, web server, and glue code (tested on 3.10–3.14). |
| **`ortools` (CP-SAT)** | Constraint programming / optimization: hard constraints as equalities and inequalities; soft goals as a weighted linear objective. |
| **`openpyxl`** | Reads one sheet per employee from `.xlsx`, writes **`Schedule`** and **`Stats`** sheets with fills for warnings. |
| **FastAPI + Uvicorn** | Optional local web UI: upload Excel, pick month/year, download the updated workbook (`app.py`, `requirements_app.txt`). |

No database and no cloud hosting: everything runs on your Mac.

## How the project is organized

```
Work_Scheduler/
├── README.md
├── app.py                    # FastAPI web wrapper (calls scheduler via subprocess)
├── requirements_app.txt      # fastapi, uvicorn, python-multipart
├── launch.sh                 # Start uvicorn (no --reload) + open browser (Mac)
├── stop.sh                   # pkill uvicorn for this app
├── Work Scheduler.app/       # Double-click Mac launcher → Terminal + launch.sh
│   └── Contents/
│       ├── Info.plist
│       ├── Resources/
│       │   └── AppIcon.icns
│       └── MacOS/
│           └── launcher
├── static/
│   └── index.html            # Single-page upload UI
├── scheduler/
│   ├── scheduler.py          # argparse CLI, wiring, warnings
│   ├── solver.py             # CP-SAT variables, hard + soft objective
│   ├── excel_io.py           # load constraints, write output sheets
│   ├── constraints.py        # targets, cell parsing, feasibility hints
│   └── requirements.txt      # ortools, openpyxl
```

**Design (short):** `excel_io.load_constraints` builds three matrices over `(day × employee)` for morning/night preference (`V` / `-` / `X`). `solver.build_and_solve` creates boolean assignment variables `m[d,e]`, `n[d,e]`, links them with rest and streak constraints, then minimizes a scalarized sum of soft penalties (large weights first: shift-count band, then “-” slots, then pattern reward as a negative term, then M/N imbalance). The CLI writes the solution back into the same workbook and flags soft issues in yellow. The **web UI** does not import the scheduler; it invokes the same CLI via subprocess so behavior matches the terminal.

## Setup

Create a virtual environment at the **project root** (recommended so both the CLI and web app share one Python):

```bash
cd /path/to/Work_Scheduler
python3 -m venv venv
source venv/bin/activate          # Windows: venv\Scripts\activate
pip install -r scheduler/requirements.txt
pip install -r requirements_app.txt
```

If you only use the CLI from the `scheduler/` folder, you can instead use a venv there and `pip install -r scheduler/requirements.txt` only; the web app expects the same interpreter to have **both** solver and FastAPI dependencies when you run `uvicorn` from the project root.

## Input workbook

- **Filename:** e.g. `constraints_May_2026.xlsx` (any path is fine).
- **Sheets:** one per person; **sheet name = employee name** (Latin or Hebrew names are fine as long as Excel allows them).
- **Ignored sheets:** `Schedule`, `Stats` (replaced on each successful run).

Each employee sheet must contain a header row (within the first ~30 rows) with at least:

| Date | Day | Morning | Night | Notes |
|------|-----|---------|-------|-------|

- **Date:** `YYYY-MM-DD` or Excel date; rows should cover every day of the requested `--month` / `--year`.
- **Morning / Night:** per shift on that calendar day:
  - **`V`** — available / preferred  
  - **`-`** — allowed but discouraged (soft penalty)  
  - **`X`** — unavailable (hard: cannot assign that shift)

Default **monthly targets** (edit `scheduler/constraints.py` → `DEFAULT_EMPLOYEE_TARGETS`) match the brief: Lior/Doron 14–16 (ideal 15), Amit ~13, Shaked/Amir ~8.

## Usage

### Web UI (non-technical)

1. Activate the venv and start the server from the **project root**:
   ```bash
   cd /path/to/Work_Scheduler
   source venv/bin/activate
   pip install -r requirements_app.txt -r scheduler/requirements.txt   # once
   uvicorn app:app --reload
   ```
2. Open **http://localhost:8000** in your browser.
3. Upload your `.xlsx`, choose month and year, click **Generate Schedule**, then download the updated file (same workbook now includes **Schedule** and **Stats**).

The `POST /generate` handler saves the upload to a temp file, runs `python scheduler/scheduler.py --file … --month … --year …` (60s timeout), and returns the updated Excel on success or a JSON error on failure.

### Mac double-click launcher

- **`Work Scheduler.app`** — Opens **Terminal** and runs **`launch.sh`** (uvicorn **without** `--reload`, then opens **http://localhost:8000** after 2 seconds). Leave the Terminal window open while you use the site; close it or press Ctrl+C to stop the server.
- **`stop.sh`** — Optional: `./stop.sh` stops a running `uvicorn app:app` (`pkill`).

Ensure the launcher is executable:

```bash
chmod +x "Work Scheduler.app/Contents/MacOS/launcher"
chmod +x launch.sh
```

### Command-line interface

```bash
cd /path/to/Work_Scheduler
source venv/bin/activate
python scheduler/scheduler.py --file /path/to/constraints_May_2026.xlsx --month 5 --year 2026
```

Or from inside `scheduler/`:

```bash
cd scheduler
python scheduler.py --file /path/to/constraints_May_2026.xlsx --month 5 --year 2026
```

Options:

| Flag | Meaning |
|------|---------|
| `--file` | Path to the Excel constraints file (required). |
| `--month` | Calendar month `1`–`12` (required). |
| `--year` | Four-digit year (required). |
| `--time-limit` | CP-SAT wall time in seconds (default **25**; stay under ~30s for a full month). |
| `--explain` | After solving, print a day-by-day narrative and a month-end soft snapshot (targets, imbalance). |

On **success**, the tool appends/replaces:

- **`Schedule`** — Date, Day, Morning name, Night name, Notes/Warnings (yellow row if that day uses a `-` slot for the assigned person).
- **`Stats`** — per-employee morning/night/total vs target band; rows with non-`OK` status are highlighted in yellow.

On **infeasibility** (or timeout with no solution), it prints CP-SAT status and **necessary** checks (e.g. a day with no legal morning or night cover, or only one person covering both shifts). Global reasons (turnaround, max streaks, max 6 days in 7) may still block a month even when each day looks locally feasible.

## Hard rules (always enforced)

1. Exactly **one** morning and **one** night assignee per day (they must be **different** people: no same-day double shift).  
2. No **night on day *d*** then **morning on day *d*+1** for the same person (12h turnaround).  
3. No assignment on **`X`** for that shift.  
4. At most **6 workdays** in any sliding window of **7** calendar days.  
5. No **3** consecutive night shifts; no **3** consecutive morning shifts.

## Soft goals (priority via weighting)

1. Stay near each person’s **target band / ideal** total shifts.  
2. Prefer **`V`** over **`-`** assignments.  
3. Reward the pattern **Morning(*d*) → Night(*d*+1) → off *d*+2 and *d*+3**.  
4. Penalize **morning vs night** imbalance per person.

Weights live in `constraints.py` so you can tune tier ordering without touching the solver API.

## Troubleshooting

- **Web UI / launcher: “Address already in use”** — something else is using port **8000**, or an old uvicorn is still running. Run `./stop.sh` or quit the old Terminal tab, then try again.
- **“No employee available for morning/night”** — fix `X` patterns for that date.  
- **“Only one eligible employee…”** — one person is the only cover for both shifts that day.  
- **Still infeasible** — relax `X` cells or extend the month boundary rules (e.g. last-day night vs next month) in `solver.py` if your operation needs cross-month coupling.

## License

Internal / project use unless you add a license file.
