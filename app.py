"""
Local web wrapper for the Work Scheduler CLI (scheduler/ is not modified here).
"""

from __future__ import annotations

import os
import subprocess
import sys
import tempfile
from pathlib import Path

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask

BASE_DIR = Path(__file__).resolve().parent

app = FastAPI(title="Work Scheduler")

app.mount(
    "/static",
    StaticFiles(directory=str(BASE_DIR / "static")),
    name="static",
)


def _remove_file(path: str) -> None:
    try:
        os.unlink(path)
    except OSError:
        pass


@app.get("/")
async def root() -> FileResponse:
    return FileResponse(BASE_DIR / "static" / "index.html", media_type="text/html")


@app.post("/generate", response_model=None)
async def generate(
    file: UploadFile = File(...),
    month: int = Form(...),
    year: int = Form(...),
) -> FileResponse | JSONResponse:
    if not file.filename or not file.filename.lower().endswith((".xlsx", ".xlsm")):
        return JSONResponse(
            status_code=400,
            content={"error": "Please upload an Excel file (.xlsx)."},
        )

    fd, tmp_path = tempfile.mkstemp(suffix=".xlsx", prefix="constraints_")
    os.close(fd)
    try:
        content = await file.read()
        with open(tmp_path, "wb") as f:
            f.write(content)

        cmd = [
            sys.executable,
            str(BASE_DIR / "scheduler" / "scheduler.py"),
            "--file",
            tmp_path,
            "--month",
            str(month),
            "--year",
            str(year),
        ]
        try:
            proc = subprocess.run(
                cmd,
                capture_output=True,
                text=True,
                timeout=60,
                cwd=str(BASE_DIR),
            )
        except subprocess.TimeoutExpired:
            _remove_file(tmp_path)
            return JSONResponse(
                status_code=400,
                content={
                    "error": "The scheduler took longer than 60 seconds and was stopped. "
                    "Try a smaller file or increase the time limit later."
                },
            )

        if proc.returncode != 0:
            parts = []
            if proc.stderr and proc.stderr.strip():
                parts.append(proc.stderr.strip())
            if proc.stdout and proc.stdout.strip():
                parts.append(proc.stdout.strip())
            err = "\n".join(parts) if parts else f"Scheduler exited with code {proc.returncode}."
            _remove_file(tmp_path)
            return JSONResponse(status_code=400, content={"error": err})

        safe_name = file.filename.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
        if not safe_name.lower().endswith(".xlsx"):
            safe_name = safe_name + ".xlsx" if "." not in safe_name else safe_name
        download_name = safe_name

        return FileResponse(
            tmp_path,
            filename=download_name,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            background=BackgroundTask(_remove_file, tmp_path),
        )
    except Exception as ex:
        _remove_file(tmp_path)
        return JSONResponse(
            status_code=400,
            content={"error": f"Server error: {ex}"},
        )
