"""Measure two fault-injection experiments and preserve live Prometheus evidence."""
import argparse
import concurrent.futures
import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / "06-lab-complete/benchmark-observability/production"
REPORTS = ROOT / "reports"
COMPOSE = ["docker", "compose", "-p", "k5-day14-observability"]


def api(path):
    with urllib.request.urlopen("http://localhost:9090" + path, timeout=15) as response:
        return json.load(response)


def experiment(name, overrides, expected):
    env = {**os.environ, **overrides}
    started = time.monotonic()
    timestamp = datetime.now(timezone.utc).isoformat()
    subprocess.run(COMPOSE + ["up", "-d", "--no-deps", "--scale", "agent=3", "agent"],
                   cwd=STACK, env=env, check=True)
    stopped = threading.Event()
    counts = Counter()
    lock = threading.Lock()

    def traffic():
        while not stopped.is_set():
            req = urllib.request.Request("http://localhost:8080/ask", method="POST",
                data=b'{"question":"Explain Docker multi-stage build"}',
                headers={"Content-Type": "application/json", "X-API-Key": "day14-lab-key"})
            try:
                with urllib.request.urlopen(req, timeout=15) as response:
                    code = response.status
                    response.read()
            except urllib.error.HTTPError as exc:
                code = exc.code
                exc.close()
            except OSError:
                code = "connection_error"
            with lock:
                counts[str(code)] += 1

    observations = []
    firing_times = {}
    try:
        with concurrent.futures.ThreadPoolExecutor(max_workers=30) as pool:
            futures = [pool.submit(traffic) for _ in range(30)]
            while time.monotonic() - started < 300:
                data = api("/api/v1/alerts")
                elapsed = round(time.monotonic() - started, 1)
                states = {a["labels"]["alertname"]: a["state"] for a in data["data"]["alerts"]}
                observations.append({"elapsed_s": elapsed, "alerts": data["data"]["alerts"]})
                for alert, state in states.items():
                    if state == "firing":
                        firing_times.setdefault(alert, elapsed)
                print(name, elapsed, states, dict(counts), flush=True)
                progress = {"name": name, "started_at_utc": timestamp, "environment": overrides,
                    "measurement_origin": "before docker compose up recreates agents",
                    "poll_interval_s": 5, "first_firing_s": firing_times,
                    "http_status_counts": dict(counts), "observations": observations}
                (REPORTS / f"chaos-{name}-progress.json").write_text(json.dumps(progress, indent=2), encoding="utf-8")
                if expected in firing_times:
                    if name == "A" or sum(s == "firing" for s in states.values()) >= 2:
                        break
                time.sleep(5)
            else:
                stopped.set()
                raise RuntimeError(f"{name}: expected alert did not fire: {states}")
            if name == "B":
                captured = subprocess.run([sys.executable, str(ROOT / "scripts/capture_observability.py")],
                                          cwd=ROOT)
                if captured.returncode:
                    stopped.set()
                    raise RuntimeError("Screenshot capture failed; progress is saved")
            stopped.set()
            for f in futures:
                f.result()
    finally:
        stopped.set()
    return {"name": name, "started_at_utc": timestamp, "environment": overrides,
            "measurement_origin": "before docker compose up recreates agents",
            "poll_interval_s": 5, "first_firing_s": firing_times,
            "http_status_counts": dict(counts), "observations": observations}


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--only-b", action="store_true")
    args = parser.parse_args()
    REPORTS.mkdir(exist_ok=True)
    results = json.loads((REPORTS / "chaos.json").read_text(encoding="utf-8")) if args.only_b else []
    try:
        if not args.only_b:
            results.append(experiment("A", {"MOCK_ERROR_RATE": "0.2", "MOCK_SLOW_RATE": "0.03"},
                                      "AgentHighErrorRate"))
        (REPORTS / "chaos.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        results.append(experiment("B", {"MOCK_ERROR_RATE": "0.01", "MOCK_SLOW_RATE": "0.3"},
                                  "AgentHighLatencyP95"))
    finally:
        (REPORTS / "chaos.json").write_text(json.dumps(results, indent=2), encoding="utf-8")
        subprocess.run(COMPOSE + ["up", "-d", "--no-deps", "--scale", "agent=3", "agent"],
                       cwd=STACK, check=True)


if __name__ == "__main__":
    main()
