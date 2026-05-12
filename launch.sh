#!/bin/bash
# Work Scheduler — start uvicorn (no --reload) and open the app in the browser.
set -e
cd "$(dirname "$0")"
source venv/bin/activate
(sleep 2 && open "http://localhost:8000") &
exec uvicorn app:app --host 127.0.0.1 --port 8000
