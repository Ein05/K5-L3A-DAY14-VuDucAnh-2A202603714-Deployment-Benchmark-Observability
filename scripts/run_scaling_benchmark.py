"""Run the prescribed Locust benchmark without Compose resetting the replicas."""
import argparse
import json
import subprocess
import time
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / "06-lab-complete/benchmark-observability/production"
COMPOSE = ["docker", "compose", "-p", "k5-day14-observability"]


def run(*args, capture=False):
    return subprocess.run(COMPOSE + list(args), cwd=STACK, text=True,
                          encoding="utf-8", capture_output=capture, check=True)


def agents():
    return run("ps", "--status", "running", "-q", "agent", capture=True).stdout.split()


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--replicas", required=True, type=int, choices=[1, 3])
    args = parser.parse_args()
    run("up", "-d", "--scale", f"agent={args.replicas}")
    time.sleep(15)  # Docker DNS / Nginx / Prometheus refresh interval
    before = agents()
    assert len(before) == args.replicas, before
    command = ["run", "--rm", "--no-deps", "locust", "-f", "/mnt/locust/locustfile.py",
               "--host", "http://nginx", "--headless", "-u", "100", "-r", "10", "-t", "2m",
               "--only-summary", "--csv", f"/mnt/results/scale_{args.replicas}"]
    started = datetime.now(timezone.utc).isoformat()
    result = subprocess.run(COMPOSE + command, cwd=STACK, text=True, encoding="utf-8",
                            capture_output=True)
    after = agents()
    out = STACK / "benchmark-results"
    (out / f"scale_{args.replicas}_run.log").write_text(
        result.stdout + result.stderr, encoding="utf-8")
    metadata = {"started_at_utc": started, "replicas": args.replicas,
                "before": before, "after": after, "users": 100, "duration_seconds": 120,
                "command": COMPOSE + command, "exit_code": result.returncode,
                "replica_count_verified": len(before) == len(after) == args.replicas}
    (out / f"scale_{args.replicas}_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8")
    print(json.dumps(metadata, indent=2), flush=True)
    print(result.stdout[-5000:] + result.stderr[-1500:], flush=True)
    assert metadata["replica_count_verified"]
    assert result.returncode in (0, 1), result.returncode


if __name__ == "__main__":
    main()
