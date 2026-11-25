"""Capture real dashboard, trace and alerts pages, plus matching JSON evidence."""
import argparse
import json
import subprocess
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
STACK = ROOT / "06-lab-complete/benchmark-observability/production"
SHOTS = ROOT / "screenshots"
REPORTS = ROOT / "reports"


def get(url):
    with urllib.request.urlopen(url, timeout=20) as response:
        return json.load(response)


def trace_evidence():
    # Jaeger 2.23 uses API v3 and returns OTLP resourceSpans.
    # Schema: https://github.com/jaegertracing/jaeger-idl/blob/main/proto/api_v3/query_service.proto
    now = datetime.now(timezone.utc)
    query = urllib.parse.urlencode({"query.service_name": "observable-agent", "query.search_depth": "100",
        "query.start_time_min": (now - timedelta(hours=1)).isoformat(),
        "query.start_time_max": now.isoformat()})
    raw = get("http://localhost:16686/api/v3/traces?" + query)
    grouped = {}
    for resource in raw["result"].get("resourceSpans", []):
        for scope in resource.get("scopeSpans", []):
            for span in scope.get("spans", []):
                trace_id = span["traceId"]
                trace = grouped.setdefault(trace_id, {"traceID": trace_id, "spans": []})
                trace["spans"].append({
                    "spanID": span["spanId"], "operationName": span["name"],
                    "startTime": int(span["startTimeUnixNano"]) // 1000,
                    "duration": (int(span["endTimeUnixNano"]) - int(span["startTimeUnixNano"])) // 1000,
                    "tags": [{"key": "error", "value": span.get("status", {}).get("code") == 2}],
                    "events": span.get("events", []), "otlp": span})
    traces = list(grouped.values())
    def duration(trace):
        spans = trace["spans"]
        return max(s["startTime"] + s["duration"] for s in spans) - min(s["startTime"] for s in spans)
    slow = max(traces, key=duration)
    errors = [t for t in traces if any(
        tag["key"] == "error" and tag["value"] is True
        for span in t["spans"] for tag in span.get("tags", []))]
    assert errors, "Generate upstream errors before capturing"
    error = errors[0]
    logs = subprocess.run(["docker", "compose", "-p", "k5-day14-observability", "logs",
                           "--no-color", "agent"], cwd=STACK, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", check=True)
    linked_logs = []
    for line in (logs.stdout + logs.stderr).splitlines():
        if "{" not in line:
            continue
        try:
            item = json.loads(line[line.index("{"):])
        except ValueError:
            continue
        if item.get("trace_id") in (slow["traceID"], error["traceID"]):
            linked_logs.append(item)
    evidence = {"api": "v3", "query": query, "raw_otlp": raw,
                "slow": slow, "error": error, "linked_logs": linked_logs}
    assert any(x.get("trace_id") == slow["traceID"] for x in linked_logs)
    (REPORTS / "traces.json").write_text(json.dumps(evidence, indent=2, ensure_ascii=False), encoding="utf-8")
    return slow["traceID"], error["traceID"]


def metrics_evidence():
    queries = {
        "avg_seconds": 'sum(rate(http_request_duration_seconds_sum{job="agent",route="/ask"}[1m])) / sum(rate(http_request_duration_seconds_count{job="agent",route="/ask"}[1m]))',
        "p95_seconds": 'histogram_quantile(0.95,sum by(le)(rate(http_request_duration_seconds_bucket{job="agent",route="/ask"}[1m])))',
        "rps_by_instance": 'sum by(instance)(rate(http_requests_total{job="agent",route="/ask"}[1m]))',
        "tokens_per_second": 'sum by(type)(rate(llm_tokens_total{job="agent"}[1m]))',
        "question_histogram_count": 'sum(agent_question_length_chars_count{job="agent"})',
    }
    evidence = {name: {"query": query, "response": get(
        "http://localhost:9090/api/v1/query?" + urllib.parse.urlencode({"query": query}))}
        for name, query in queries.items()}
    (REPORTS / "observability-metrics.json").write_text(json.dumps(evidence, indent=2), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--alerts-only", action="store_true")
    args = parser.parse_args()
    SHOTS.mkdir(exist_ok=True)
    REPORTS.mkdir(exist_ok=True)
    with sync_playwright() as p:
        browser = p.chromium.launch(channel="msedge", headless=True)
        page = browser.new_page(viewport={"width": 1600, "height": 1100}, timezone_id="Asia/Bangkok")
        if not args.alerts_only:
            metrics_evidence()
            page.goto("http://localhost:3000/d/day14-agent-overview/agent?from=now-5m&to=now&kiosk",
                      wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(6000)
            page.screenshot(path=str(SHOTS / "grafana-dashboard.png"), full_page=True)
            slow, error = trace_evidence()
            for name, trace_id in (("jaeger-slow-trace.png", slow), ("jaeger-error-trace.png", error)):
                page.goto("http://localhost:16686/trace/" + trace_id, wait_until="networkidle", timeout=60000)
                page.wait_for_timeout(2500)
                # Expand spans so the slow LLM step and exception attributes are visible.
                for label in ("chat mock-llm-small", "chat mock-llm-large"):
                    matches = page.get_by_text(label, exact=False)
                    if matches.count():
                        matches.first.click()
                        break
                page.screenshot(path=str(SHOTS / name), full_page=True)
        page.goto("http://localhost:9090/alerts", wait_until="networkidle", timeout=60000)
        page.wait_for_timeout(2500)
        page.screenshot(path=str(SHOTS / "prometheus-alert-firing.png"), full_page=True)
        (REPORTS / "alerts.json").write_text(json.dumps(get("http://localhost:9090/api/v1/alerts"), indent=2), encoding="utf-8")
        browser.close()
    print("Screenshots saved to", SHOTS, flush=True)


if __name__ == "__main__":
    main()
