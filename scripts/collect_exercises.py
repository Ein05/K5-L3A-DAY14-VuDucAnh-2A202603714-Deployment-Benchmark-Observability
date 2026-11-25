"""Collect real HTTP evidence for Parts 1 and 4; no credentials in the report."""
import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def request(base, path, body=None, headers=None, method=None):
    data = None if body is None else json.dumps(body).encode("utf-8")
    req = urllib.request.Request(base + path, data=data, method=method,
                                 headers={"Content-Type": "application/json", **(headers or {})})
    try:
        response = urllib.request.urlopen(req, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        raw = response.read().decode("utf-8")
        try:
            payload = json.loads(raw)
        except ValueError:
            payload = raw
        safe_headers = {k: v for k, v in response.headers.items()
                        if k.lower() in ("content-type", "retry-after", "x-ratelimit-limit")}
        return {"status": response.status, "headers": safe_headers, "body": payload}


@contextmanager
def agent(folder, **env):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    process_env = {**os.environ, "PYTHONIOENCODING": "utf-8", **env}
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen([sys.executable, "-m", "uvicorn", "app:app", "--host",
                                 "127.0.0.1", "--port", str(port)], cwd=ROOT / folder,
                                env=process_env, stdout=log, stderr=log)
        base = f"http://127.0.0.1:{port}"
        try:
            for _ in range(100):
                try:
                    request(base, "/openapi.json")
                    break
                except OSError:
                    if proc.poll() is not None:
                        log.seek(0)
                        raise RuntimeError(log.read().decode("utf-8", "replace"))
                    time.sleep(0.1)
            else:
                raise TimeoutError(folder)
            yield base
        finally:
            proc.terminate()
            proc.wait(15)


def main():
    report = {"measured_at_utc": datetime.now(timezone.utc).isoformat()}
    with agent("01-localhost-vs-production/develop") as base:
        report["part1"] = request(base, "/ask?question=Hello", method="POST")
        assert report["part1"]["status"] == 200
    with agent("01-localhost-vs-production/production", DEBUG="false") as base:
        report["part1_production"] = {
            p: request(base, p) for p in ("/health", "/ready")}
    with agent("04-api-gateway/develop", AGENT_API_KEY="lab-evidence-temporary") as base:
        report["part4_api_key"] = {
            "missing": request(base, "/ask", {"question": "Hello"}),
            "valid": request(base, "/ask", {"question": "Hello"},
                             {"X-API-Key": "lab-evidence-temporary"})}
    with agent("04-api-gateway/production") as base:
        token = request(base, "/auth/token", {"username": "student", "password": "demo123"})
        assert token["status"] == 200
        headers = {"Authorization": "Bearer " + token["body"]["access_token"]}
        report["part4_jwt"] = {
            "missing": request(base, "/ask", {"question": "Hello"}),
            "valid": request(base, "/ask", {"question": "Hello"}, headers),
        }
        codes = []
        for _ in range(20):
            response = request(base, "/ask", {"question": "Rate test"}, headers)
            codes.append(response["status"])
            if response["status"] == 429:
                report["part4_jwt"]["limited"] = response
                break
        report["part4_jwt"]["burst_status_codes_after_first"] = codes
        assert response["status"] == 429
        report["part4_jwt"]["usage"] = request(base, "/me/usage", headers=headers)
    benchmark = ROOT / "06-lab-complete/benchmark-observability/develop"
    with agent("06-lab-complete/benchmark-observability/develop", AGENT_VERSION="v1",
               MOCK_ERROR_RATE="0", MOCK_SLOW_RATE="0") as base:
        regression = subprocess.run([
            sys.executable, "eval/run_eval.py", "--url", base,
            "--baseline", "reports/eval_v2_fixed.json",
            "--out", str(ROOT / "reports/eval_v1_regression.json")], cwd=benchmark,
            text=True, encoding="utf-8", capture_output=True)
        (ROOT / "reports/quality-gate-regression.txt").write_text(
            regression.stdout + regression.stderr, encoding="utf-8")
        report["quality_gate_regression_exit_code"] = regression.returncode
        assert regression.returncode == 1
    with agent("06-lab-complete/benchmark-observability/develop", AGENT_VERSION="v2",
               MOCK_ERROR_RATE="0", MOCK_SLOW_RATE="0") as base:
        response = request(base, "/ask", {"question": "What is Docker?"})
        metrics = request(base, "/metrics")
        assert response["status"] == 200
        assert 'agent_question_length_chars_count 1.0' in metrics["body"]
        report["question_length_histogram"] = "PASS: one ask increments count to 1"
    out = ROOT / "reports/exercises.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
