"""Verify the original Part 2 Compose stack and Part 5 Redis session failover."""
import argparse
import json
import os
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports"


def compose(folder, project, *args):
    result = subprocess.run(["docker", "compose", "-p", project, *args], cwd=ROOT / folder,
        text=True, encoding="utf-8", errors="replace", capture_output=True)
    if result.returncode:
        raise RuntimeError(result.stdout + result.stderr)
    return result.stdout


def http(path, body=None, base="http://localhost:8080"):
    data = None if body is None else json.dumps(body).encode("utf-8")
    with urllib.request.urlopen(urllib.request.Request(base + path, data=data,
        headers={"Content-Type": "application/json"}), timeout=15) as response:
        return {"status": response.status, "body": json.load(response)}


def wait_health(base):
    for _ in range(120):
        try:
            return http("/health", base=base)
        except OSError:
            time.sleep(1)
    raise TimeoutError(base)


def part2():
    folder, project = "02-docker/production", "k5-day14-part2"
    log = compose(folder, project, "up", "-d", "--build")
    (OUT / "part2-compose-start.log").write_text(log, encoding="utf-8")
    try:
        health = wait_health("http://localhost")
        ask = http("/ask", {"question": "Explain Docker"}, base="http://localhost")
        assert health["status"] == ask["status"] == 200
        (OUT / "part2-compose.json").write_text(json.dumps({"health": health, "ask": ask},
            indent=2, ensure_ascii=False), encoding="utf-8")
        print("Part 2 Compose: health and ask = 200", flush=True)
    finally:
        compose(folder, project, "stop")


def part5():
    obs = "06-lab-complete/benchmark-observability/production"
    compose(obs, "k5-day14-observability", "stop", "nginx", "locust")
    folder, project = "05-scaling-reliability/production", "k5-day14-scaling"
    log = compose(folder, project, "up", "-d", "--build", "--scale", "agent=3")
    (OUT / "part5-start.log").write_text(log, encoding="utf-8")
    try:
        health = wait_health("http://localhost:8080")
        assert health["body"]["storage"] == "redis"
        original = subprocess.run([sys.executable, "test_stateless.py"], cwd=ROOT / folder,
            capture_output=True, text=True, encoding="utf-8",
            env={**os.environ, "PYTHONIOENCODING": "utf-8"}, check=True)
        (OUT / "part5-stateless.txt").write_text(original.stdout + original.stderr, encoding="utf-8")
        session, responses = None, []
        for question in ("Docker", "Containers", "Kubernetes", "Load balancing", "Redis"):
            response = http("/chat", {"question": question, "session_id": session})
            responses.append(response)
            session = response["body"]["session_id"]
        history = http(f"/chat/{session}/history")
        instances = {r["body"]["served_by"] for r in responses}
        assert history["body"]["count"] == 10 and len(instances) > 1
        container = compose(folder, project, "ps", "--status", "running", "-q", "agent").split()[0]
        subprocess.run(["docker", "stop", container], check=True, capture_output=True)
        after_stop = http(f"/chat/{session}/history")
        continued = http("/chat", {"question": "Continue after an instance stopped", "session_id": session})
        final = http(f"/chat/{session}/history")
        assert after_stop["body"]["count"] == 10 and final["body"]["count"] == 12
        report = {"responses": responses, "instances": sorted(instances), "history": history,
                  "stopped_container": container, "history_after_stop": after_stop,
                  "continued": continued, "final_history": final}
        (OUT / "part5-session.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
        print("Part 5: three replicas; session count 10; after stop and continuation count 12", flush=True)
    finally:
        compose(folder, project, "stop")


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("part", choices=["2", "5"])
    args = parser.parse_args()
    OUT.mkdir(exist_ok=True)
    part2() if args.part == "2" else part5()
