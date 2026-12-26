#!/usr/bin/env python3
"""Local UI screenshot capture helper (runs FastAPI + Vite + headless Chrome locally).

Run locally on any workstation with Chrome/Chromium installed:
    python3 scripts/capture_ui_screenshots.py
"""
import os
import shutil
import subprocess
import time
import urllib.request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
OUT_DIR = os.path.join(ROOT, "screenshots")


def main() -> None:
    os.makedirs(OUT_DIR, exist_ok=True)
    chrome = shutil.which("google-chrome") or shutil.which("chromium") or shutil.which("chromium-browser")
    if not chrome:
        raise RuntimeError("No local Chrome/Chromium executable found on PATH.")

    env = {**os.environ, "PYTHONPATH": f"{os.path.join(ROOT, 'backend')}:{ROOT}"}
    uv = subprocess.Popen(
        ["python3", "-m", "uvicorn", "backend.main:app", "--host", "127.0.0.1", "--port", "8000"],
        cwd=ROOT, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    vt = subprocess.Popen(
        ["npx", "vite", "--host", "127.0.0.1", "--port", "5173"],
        cwd=os.path.join(ROOT, "frontend"), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )
    try:
        for _ in range(30):
            try:
                if (
                    urllib.request.urlopen("http://127.0.0.1:8000/api/health", timeout=2).status == 200
                    and urllib.request.urlopen("http://127.0.0.1:5173/", timeout=2).status == 200
                ):
                    break
            except Exception:
                time.sleep(0.5)

        tabs = [
            ("map", "01_map_and_env_layer.png"),
            ("compare", "02_two_facility_comparison.png"),
            ("dashboard", "03_dashboard_provenance_env.png"),
            ("chat", "04_voice_chatbot_mode_gate.png"),
        ]
        for tab, fname in tabs:
            out_path = os.path.join(OUT_DIR, fname)
            subprocess.run(
                [
                    chrome,
                    "--headless=new",
                    "--no-sandbox",
                    "--disable-gpu",
                    "--window-size=1440,1080",
                    "--virtual-time-budget=4000",
                    f"--screenshot={out_path}",
                    f"http://127.0.0.1:5173/?tab={tab}",
                ],
                check=True,
                timeout=30,
            )
            print(f"Captured {out_path}")
    finally:
        vt.terminate()
        uv.terminate()


if __name__ == "__main__":
    main()
