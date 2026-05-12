#!/bin/bash
# Stop the Work Scheduler uvicorn server started by launch.sh
pkill -f "uvicorn app:app" || true
echo "Stopped (if a matching uvicorn was running)."
