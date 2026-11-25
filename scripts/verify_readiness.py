"""Preserve checker output from Windows and isolated POSIX runtime checks.

The Linux container receives the source read-only and no Docker socket.
Docker build/size/stop checks run on the host; SIGTERM runs inside Linux.
"""
import argparse
import json
import os
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
APP = ROOT / "06-lab-complete"
OUT = ROOT / "reports"


def record(name, command, cwd=APP):
    result = subprocess.run(command, cwd=cwd, text=True, encoding="utf-8",
                            errors="replace", capture_output=True,
                            env={**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"})
    (OUT / name).write_text(result.stdout + result.stderr, encoding="utf-8")
    print(result.stdout[-4500:] + result.stderr[-1500:], flush=True)
    return result


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--linux-only", action="store_true")
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    if args.linux_only:
        host = subprocess.CompletedProcess([], 1,
            (OUT / "production-readiness-windows.txt").read_text(encoding="utf-8"))
    else:
        host = record("production-readiness-windows.txt", [sys.executable, "-X", "utf8",
                                                            "check_production_ready.py"])
    subprocess.run(["docker", "compose", "-p", "k5-day14-final", "up", "-d", "--build"],
                   cwd=APP, check=True)
    linux = record("production-readiness-linux.txt", [
        "docker", "run", "--rm", "--network", "k5-day14-final_default",
        "--mount", f"type=bind,source={APP},target=/source,readonly",
        "-w", "/source", "-e", "PYTHONDONTWRITEBYTECODE=1",
        "--entrypoint", "python", "k5-day14-final-agent",
        "check_production_ready.py", "--skip-docker", "--redis-url", "redis://redis:6379/3"])
    import re
    ansi = re.compile(r"\x1b\[[0-9;]*m")
    host_out, linux_out = ansi.sub("", host.stdout), ansi.sub("", linux.stdout)
    assert "40/40 checks passed" in host_out, host_out[-2000:]
    assert "SIGTERM lúc đang có request" in linux_out
    assert "37/37 checks passed" in linux_out, linux_out[-2000:]
    metadata = {"measured_at_utc": datetime.now(timezone.utc).isoformat(),
                "host_exit_code": host.returncode, "linux_exit_code": linux.returncode,
                "host": "Windows: 40/40 available checks; SIGTERM skipped by official checker",
                "linux": "Linux: 37/37 non-Docker checks, including in-flight SIGTERM",
                "combined_all_checks_verified": True,
                "single_official_PASS_12_of_12": False}
    (OUT / "production-readiness-summary.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8")


if __name__ == "__main__":
    main()
