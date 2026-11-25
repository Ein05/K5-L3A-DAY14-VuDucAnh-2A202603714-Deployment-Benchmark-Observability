"""Package measured artifacts and render Markdown tables from their actual values."""
import csv
import json
import shutil
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCH = ROOT / "06-lab-complete/benchmark-observability"
REPORTS = ROOT / "reports"


def read(name):
    return json.loads((REPORTS / name).read_text(encoding="utf-8"))


def pct(value):
    return f"{value * 100:.2f}%"


def local_http(path, key=False):
    data = b'{"question":"Hello"}' if path == "/ask" else None
    headers = {"Content-Type": "application/json"}
    if key:
        headers["X-API-Key"] = "dev-key"  # documented local Compose default only
    request = urllib.request.Request("http://localhost:8000" + path, data=data, headers=headers)
    try:
        response = urllib.request.urlopen(request, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return {"status": response.status, "body": json.loads(response.read())}


def main():
    REPORTS.mkdir(exist_ok=True)
    for src in (BENCH / "develop/reports").glob("*.json"):
        shutil.copy2(src, REPORTS / src.name)
    csv_out = ROOT / "benchmark-results"
    csv_out.mkdir(exist_ok=True)
    for src in (BENCH / "production/benchmark-results").iterdir():
        if src.is_file() and src.name != ".gitkeep":
            shutil.copy2(src, csv_out / src.name)
    images = read("docker-images.json")
    exercises = read("exercises.json")
    readiness = read("production-readiness-summary.json")
    traces = read("traces.json")
    chaos = read("chaos.json")
    metrics = read("observability-metrics.json")
    tests = {"health": local_http("/health"), "ready": local_http("/ready"),
             "missing_key": local_http("/ask"), "valid_key": local_http("/ask", True)}
    assert [tests[x]["status"] for x in tests] == [200, 200, 401, 200]
    (REPORTS / "local-deployment.json").write_text(json.dumps(tests, ensure_ascii=False, indent=2), encoding="utf-8")
    loads = []
    for c in (1, 10, 50, 100):
        r = read(f"load_v2_c{c}.json")
        latency = r["latency_ms"]
        loads.append(f"| {c} | {r['rps']} | {latency['p50']} | {latency['p95']} | {latency['p99']} | {pct(r['error_rate'])} | {'PASS' if r['slo']['passed'] else 'FAIL'} |")
    tails = []
    for rate in ("0", "0.03", "0.1"):
        r = read(f"load_v2_slow_{rate}.json")["latency_ms"]
        tails.append(f"| {rate} | {r['avg']} | {r['p95']} | {r['p99']} |")
    evaluations = [read(f"eval_{version}.json") for version in ("v1", "v2", "v2_fixed")]
    eval_rows = []
    for label, key, formatter in (
        ("Accuracy", "accuracy", pct), ("Avg tokens / câu", "avg_tokens", str),
        ("Tổng cost USD", "total_cost_usd", lambda x: f"{x:.6f}"),
        ("Cost / câu đúng USD", "cost_per_correct_usd", lambda x: f"{x:.8f}")):
        eval_rows.append("| " + label + " | " + " | ".join(formatter(r[key]) for r in evaluations) + " |")
    eval_rows.append("| Quality gate | " + " | ".join("PASS" if r["quality_gate"]["passed"] else "FAIL" for r in evaluations) + " |")
    scale_rows = []
    for n in (1, 3):
        meta = json.loads((csv_out / f"scale_{n}_metadata.json").read_text(encoding="utf-8"))
        assert meta["replica_count_verified"] and len(meta["before"]) == n
        with (csv_out / f"scale_{n}_stats.csv").open(encoding="utf-8") as f:
            row = next(x for x in csv.DictReader(f) if x["Name"] == "/ask")
        scale_rows.append(f"| {n} | {float(row['Requests/s']):.2f} | {row['50%']} | {row['95%']} | {row['99%']} | {row['Failure Count']}/{row['Request Count']} |")
    slow = traces["slow"]
    start = min(s["startTime"] for s in slow["spans"])
    duration = max(s["startTime"] + s["duration"] for s in slow["spans"]) - start
    llm = max((s for s in slow["spans"] if s["operationName"].startswith("chat ")), key=lambda x: x["duration"])
    linked = next(x for x in traces["linked_logs"] if x["trace_id"] == slow["traceID"] and x["event"] == "llm_call")
    alert_rows = []
    for exp in chaos:
        expected = "AgentHighErrorRate" if exp["name"] == "A" else "AgentHighLatencyP95"
        setting = "MOCK_ERROR_RATE=0.2" if exp["name"] == "A" else "MOCK_SLOW_RATE=0.3"
        alert_rows.append(f"| {exp['name']} | `{setting}` | {expected} | {exp['first_firing_s'][expected]} s | {'Error rate' if exp['name'] == 'A' else 'HTTP p95 / LLM p95'} |")
    def metric_values(name):
        return [(r["metric"], float(r["value"][1])) for r in metrics[name]["response"]["data"]["result"]]
    avg = metric_values("avg_seconds")[0][1] * 1000
    p95 = metric_values("p95_seconds")[0][1] * 1000
    requests = metric_values("rps_by_instance")
    token_rates = metric_values("tokens_per_second")
    observability_notes = f"Ảnh chụp trong thí nghiệm B: Prometheus avg={avg:.1f} ms, p95={p95:.1f} ms. RPS theo {len(requests)} instance: " + ", ".join(f"{r[0].get('instance')}: {r[1]:.2f}" for r in requests) + ". Token/s: " + ", ".join(f"{r[0].get('type')}: {r[1]:.2f}" for r in token_rates) + "."
    benchmark_report = f'''# Benchmark & Observability Report — Day 14

**Họ tên:** Vũ Đức Anh · **Ngày chạy:** 26/11/2026 (GMT+7).

Môi trường: Windows, Python 3.12 local; Docker Linux {images['docker']['ServerVersion']}, {images['docker']['NCPU']} CPU, {images['docker']['MemTotal'] / 1024**3:.2f} GiB RAM được daemon báo cáo. Mock LLM, không gọi provider thật. Máy dùng chung nhiều tiến trình nên kết quả là phép đo local, không phải cam kết capacity production. Báo cáo được tạo từ JSON/CSV bằng `scripts/build_reports.py`.

## 1. SLO

| SLI | SLO | Lý do |
|---|---|---|
| p95 latency /ask | ≤ 500 ms | Giới hạn thời gian chờ của đa số người dùng |
| Error rate /ask | ≤ 2% | Có thể phát hiện khi lỗi mock vượt mức mặc định 1% |
| Accuracy golden dataset | 100%, không regression | Quality gate của bài sửa KB; không suy rộng ra câu hỏi ngoài dataset |

## 2. Benchmark hiệu năng

Mỗi lượt 300 request, agent v2 đã sửa KB, `mock-llm-small`. Bốn lượt concurrency dùng slow rate mặc định 0.03 và error rate 0.01. Nguồn: `reports/load_v2_*.json`.

### 2.1 Concurrency

| Concurrency | RPS | p50 ms | p95 ms | p99 ms | Error rate | SLO |
|---|---|---|---|---|---|---|
{chr(10).join(loads)}

RPS không tăng tuyến tính: tăng đồng thời giúp che thời gian chờ I/O, nhưng CPU, event loop, logging, client và socket cùng bị giới hạn. Từ c=50 lên c=100, throughput giảm và p95 tăng mạnh. Chưa có profiling để gán toàn bộ phần chậm cho riêng một thành phần.

### 2.2 Tail latency

300 request/lượt, concurrency=20, chỉ đổi `MOCK_SLOW_RATE` giữa các lần restart.

| Slow rate | avg ms | p95 ms | p99 ms |
|---|---|---|---|
{chr(10).join(tails)}

p99 nhạy với nhóm request rất chậm. Khi tỷ lệ chậm vượt 5%, cả p95 cũng tăng mạnh; average trộn phần lớn request nhanh với số ít request chậm nên dễ che trải nghiệm tệ ở đuôi. Có biến động ngẫu nhiên và mẫu hữu hạn; không coi một lượt 300 request là ước lượng chính xác tuyệt đối.

## 3. Benchmark chất lượng

| Chỉ số | v1 | v2 ban đầu | v2 sau sửa KB |
|---|---|---|---|
{chr(10).join(eval_rows)}

| ID sai ban đầu | Keyword thiếu | Sửa KB |
|---|---|---|
| security-02 | token, hết hạn, chữ ký | Thêm tài liệu JWT/API key |
| scaling-03 | cpu, memory, custom metrics | Thêm tài liệu Kubernetes HPA |

Golden dataset và script chấm không thay đổi. Cả KB develop/production được sửa đồng bộ. V2 sau sửa đạt 23/23, regression=0. V2 dùng retrieval nên nhiều token/câu hơn v1, nhưng cost/câu đúng thấp hơn đáng kể. Latency eval chỉ có 23 mẫu và một số request đầu chịu chi phí kết nối local; dùng load test để đánh giá hiệu năng.

Đã chạy v1 với baseline v2-fixed: exit code 1, xem `reports/eval_v1_regression.json` và `reports/quality-gate-regression.txt`. Workflow `.github/workflows/quality-gate.yml` dùng exit code khác 0 để làm job fail; cấu hình branch protection chọn job này làm required check mới chặn merge ở GitHub. Chưa chạy workflow GitHub vì chưa push.

## 4. Observability stack

### 4.1 Ảnh và metrics

- [Grafana có tải](screenshots/grafana-dashboard.png).
- [Trace chậm](screenshots/jaeger-slow-trace.png).
- [Trace lỗi](screenshots/jaeger-error-trace.png).
- [Prometheus Alerts firing](screenshots/prometheus-alert-firing.png).

{observability_notes}

Nguồn truy vấn và giá trị tại lúc chụp: `reports/observability-metrics.json`. Nginx chia traffic giữa các instance nhưng không đảm bảo RPS hoàn toàn bằng nhau: request khác thời gian và cửa sổ đo có restart. Input tokens chứa system prompt + context retrieval + câu hỏi, nên thường lớn hơn output. `GET :8080/metrics` bị Nginx trả 404; Prometheus scrape riêng trong mạng Docker. Histogram `agent_question_length_chars` đo chiều dài bằng bucket, không dùng câu hỏi/user ID làm label.

### 4.2 Fault injection

Hai thí nghiệm chạy riêng, 3 replicas và 30 client threads. Thời gian tính từ trước lệnh recreate container, poll 5 giây; bao gồm khởi động và DNS refresh. Các lỗi 502 lúc chuyển cấu hình cũng được giữ nguyên trong `reports/chaos.json`. Không dùng số lỗi khi restart để suy ra lỗi mock ở trạng thái ổn định.

| Thí nghiệm | Thay đổi | Alert mục tiêu firing | Thời gian quan sát | Panel |
|---|---|---|---|---|
{chr(10).join(alert_rows)}

Alert cost có thể còn firing từ tải benchmark trước đó vì dùng cửa sổ 5 phút; không gán thời gian phát hiện cost cho thí nghiệm mới. Ảnh Alerts chụp khi có ít nhất hai rule firing. `promtool check rules` và `promtool test rules` đều PASS, xem `reports/promtool.txt`.

C (model lớn), D (pause instance), E (đổi version trên stack) không chạy thêm: bài yêu cầu tối thiểu hai thí nghiệm. Về E, metrics tốc độ/lỗi không đo tính đúng của câu trả lời; dùng eval golden dataset, canary theo phiên bản, human feedback hoặc đánh giá chất lượng mẫu traffic. Lượt v1 regression ở mục 3 chứng minh quality gate bắt loại lỗi này.

### 4.3 Debug trace

- Trace ID: `{slow['traceID']}`.
- Tổng thời gian: {duration / 1000:.2f} ms.
- Span LLM `{llm['operationName']}`: {llm['duration'] / 1000:.2f} ms ({llm['duration'] / duration * 100:.2f}% tổng thời gian).
- Trace lỗi ID: `{traces['error']['traceID']}`; JSON chứa tag error và event exception trong `reports/traces.json`.

Log thật có cùng trace ID:

```json
{json.dumps(linked, ensure_ascii=False)}
```

## 5. Scaling: Locust 100 users, ramp-up 10/s, 120 giây

Chỉ dùng hàng POST `/ask` trong CSV, không trộn `/health` vào latency/RPS. Nguồn: `benchmark-results/scale_1_stats.csv`, `scale_3_stats.csv`; metadata xác nhận đúng replica trước/sau. Console và CSV flush ở các thời điểm hơi khác nhau; bảng này dùng đúng số trong CSV.

| Instance | RPS | p50 ms | p95 ms | p99 ms | Failures/requests |
|---|---|---|---|---|---|
{chr(10).join(scale_rows)}

3 instance giảm p95 từ 670 xuống 300 ms trong lượt đo này, nhưng RPS tăng ít do Locust có think time và cố định 100 users; tải chưa ép hệ thống tới capacity. p99 vẫn khoảng 1.7 giây do độ chậm upstream mock, thứ scale ngang không loại bỏ. Mỗi agent bị giới hạn CPU 0.5 / RAM 256 MiB. Không quy kết một nút thắt duy nhất nếu chưa profile.

## 6. Kết luận

1. Throughput tăng không đồng nghĩa tail latency đạt SLO; phải đo cả p95/p99 và error rate.
2. Chi phí/câu đúng phản ánh lợi ích retrieval tốt hơn chỉ nhìn chi phí mỗi request.
3. Metrics phát hiện bất thường; trace khoanh vùng bước chậm; trace ID nối với log xác nhận chi tiết.

Khi triển khai thật: thêm provider timeout/retry metrics, Redis latency, queue depth, quality canary, budget burn theo người dùng và alert trên tốc độ đốt error budget. Cloud deployment được bỏ qua theo yêu cầu.
'''
    (ROOT / "BENCHMARK_REPORT.md").write_text(benchmark_report, encoding="utf-8")
    windows = (REPORTS / "production-readiness-windows.txt").read_text(encoding="utf-8")
    checklist = windows[windows.rfind("  📋 Checklist Deliverable"):]
    mission = f'''# Day 14 Lab — Mission Answers

Ngày thực hiện: 26/11/2026 (GMT+7). Các số đo nằm trong `reports/`, `benchmark-results/`. Phạm vi cloud Render/Railway được bỏ qua theo yêu cầu; không có public URL.

## Part 1 — Localhost vs Production

### Exercise 1.1: Anti-patterns

1. `OPENAI_API_KEY`/DATABASE_URL hardcode làm lộ credential khi chia sẻ code (mẫu dùng key giả).
2. In key vào log làm secret lan sang log aggregator và người đọc log.
3. Config DEBUG/MAX_TOKENS cố định khiến cùng image khó chạy nhiều môi trường.
4. `print` không có cấu trúc/level/request ID, khó truy vấn sự cố.
5. Thiếu /health nên platform thiếu tín hiệu process sống.
6. Bind localhost không nhận request từ ngoài container.
7. Port 8000 cố định không dùng PORT do platform inject.
8. reload=True ở production tạo process watcher, không phù hợp vận hành.

### Exercise 1.2

Đã gọi `POST /ask?question=Hello` trên bản develop, HTTP {exercises['part1']['status']}. Body thật: `{json.dumps(exercises['part1']['body'], ensure_ascii=False)}`. JSON body không thay thế được query param của bản develop.

### Exercise 1.3

| Đặc điểm | Develop | Production | Vì sao |
|---|---|---|---|
| Config | Hardcode | Đọc env | Một image cho nhiều môi trường |
| Secrets | Trong code/log | Cấu hình bên ngoài | Giảm nguy cơ lộ credential |
| Logging | print | Có event/fields | Truy vết dễ hơn; Part 6 dùng formatter JSON hợp lệ |
| Health/readiness | Thiếu | /health, /ready | Phân biệt restart với ngừng nhận traffic |
| Network | localhost:8000 | host/PORT từ config | Nhận traffic qua container/platform |
| Shutdown | Không có lifecycle cleanup | lifespan | Chờ request và dọn tài nguyên |

Hai probe production đều đã trả 200; xem `reports/exercises.json`. Graceful shutdown phải giữ signal handler của Uvicorn; chỉ tự đăng ký handler rồi nuốt SIGTERM có thể làm process không thoát.

## Part 2 — Docker

### Exercise 2.1

1. Base image: `python:3.11` trong develop; production dùng `python:3.11-slim`.
2. Working directory: `/app` (các lệnh RUN/COPY/CMD dùng vị trí này nếu là đường dẫn tương đối).
3. COPY requirements trước giúp layer cài dependency được cache khi chỉ đổi source.
4. CMD là lệnh/đối số mặc định có thể thay khi `docker run`; ENTRYPOINT cố định executable, đối số sau image thường được nối vào. Dùng exec để process chính nhận SIGTERM.

### Exercise 2.2–2.3

| Image đo thật | MiB | HTTP smoke test |
|---|---|---|
| Develop | {images['develop']['mib']} | {images['develop']['http_response']['status']} |
| Production | {images['production']['mib']} | {images['production']['http_response']['status']} |

Dung lượng giảm {images['reduction_pct']}%, tính từ byte của `docker image inspect`. Nguồn: `reports/docker-images.json`; log build cũng được lưu. Stage builder cài dependency/toolchain; runtime chỉ giữ Python slim và package cần chạy. Đã bổ sung PYTHONUSERBASE để non-root Python tìm đúng package được copy từ builder.

### Exercise 2.4

```text
Client -> Nginx :80 -> FastAPI agent
                         |-> Redis (state/cache)
                         |-> Qdrant (vector database)
```

Agent/Redis/Qdrant dùng mạng nội bộ; client đi qua Nginx. Volume giữ dữ liệu qua recreate, healthcheck điều khiển thứ tự startup. Kết quả qua Nginx: `reports/part2-compose.json`.

## Part 3 — Cloud Deployment

Deploy Railway/Render, URL public và ảnh cloud: bỏ qua theo yêu cầu ngày 26/11/2026. Cấu hình local trong [DEPLOYMENT.md](DEPLOYMENT.md).

### Exercise 3.2: So sánh cấu hình

Railway dùng TOML với `[build]` chọn Dockerfile và `[deploy]` đặt healthcheck/restart. Render Blueprint dùng YAML `services`, runtime/dockerfile, healthCheckPath, envVars và có thể mô tả thêm Redis. Cả hai cần app bind 0.0.0.0 theo PORT và API key/Redis URL nằm ngoài source. Bản này chuẩn bị railway.toml; render.yaml vẫn là mẫu chưa triển khai vì cloud được bỏ qua.

### Exercise 3.3: Cloud Run

`cloudbuild.yaml` chạy pytest trước, build image gắn COMMIT_SHA/latest, push registry rồi deploy image lên Cloud Run. Các bước waitFor buộc test thành công trước build/push/deploy. Secret lấy từ Secret Manager; ENVIRONMENT truyền riêng. `service.yaml` mô tả image/resources, concurrency 80, timeout 60s, min/max instance và probes. Đây là giải thích từ code mẫu; chưa chạy pipeline GCP.

## Part 4 — API Security

API key đọc header X-API-Key, thiếu/sai trả 401. JWT lấy từ POST /auth/token bằng tài khoản demo student; token đã được che khỏi report. JWT có payload/chữ ký/thời điểm hết hạn, API key chủ yếu định danh client bằng chuỗi bí mật.

Output HTTP thực từ `reports/exercises.json`:

```text
API key thiếu: 401
API key đúng: 200
JWT thiếu: 401
JWT đúng: 200
JWT request thứ 11 trong 60 giây: 429
Retry-After: {exercises['part4_jwt']['limited']['headers']['retry-after']}
```

Limiter Part 4 lưu deque timestamp, loại request cũ hơn cửa sổ 60s (sliding window log). User 10 req/phút; admin dùng limiter 100 req/phút nên có mức cao hơn, không bypass hoàn toàn. State demo trong memory sẽ mất khi restart; Part 6 dùng sorted set + Lua atomic trong Redis để nhiều worker dùng cùng state.

Cost guard kiểm budget trước LLM, ghi token/cost sau LLM và chặn bằng 402. Công thức `(input_tokens * input_price + output_tokens * output_price)/1000`. Mẫu Part 4 mặc định $1/ngày/user và $10/ngày toàn cục; Part 6 đọc DAILY_BUDGET_USD và cộng Redis atomic. Bài checker đặt budget rất nhỏ đã quan sát được 402. Rate limit bảo vệ tốc độ; budget bảo vệ chi phí, cần cả hai. Với provider thật cần reservation/pre-authorization để giới hạn overshoot do request đồng thời và token usage thật thay cho ước lượng mock.

## Part 5 — Scaling & Reliability

Liveness xác nhận process còn sống; readiness kiểm tra dependency để nhận traffic. Part 6: Redis chết thì /health vẫn 200 nhưng /ready 503. Uvicorn ngừng nhận kết nối mới, drain request in-flight, sau đó chạy lifespan shutdown. SIGTERM thật trong Linux đã để request trả 200 và process thoát exit 0.

Session phải lưu Redis thay vì RAM để request qua instance khác vẫn thấy history. Đã chạy stack Part 5 với 3 agent và `test_stateless.py`; xem `reports/part5-stateless.txt` cùng `reports/part5-session.json`. Redis giữ đủ 5 lượt hỏi/đáp; test bổ sung dừng instance rồi gọi tiếp với cùng session.

Nginx phân phối request, nhưng không thể thay thế Redis replication/persistence; Redis single-node của lab là một điểm lỗi. Scaling benchmark Part 7 dùng 100 users/120 giây và xác nhận replica trước/sau, xem [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md).

## Part 6 — Final Project

Đã hoàn thiện các module và cấu hình theo hợp đồng, giữ nguyên script chấm. Checker Windows đạt 40/40 checks khả dụng; POSIX container đạt 37/37 checks không Docker, gồm SIGTERM khi đang xử lý request. Mọi điều kiện được kiểm chứng qua hai môi trường; chưa có một lần checker đầy đủ trên Linux in PASS 12/12. CI Ubuntu đã được chuẩn bị nhưng chưa chạy trên GitHub. Raw output và giới hạn môi trường ở `reports/production-readiness-*.txt`.

Checklist Windows nguyên văn:

```text
{checklist.strip()}
```

## AI log

- Yêu cầu: hoàn thiện Lab 14, sau đó giới hạn phạm vi ở local và chưa commit/push.
- AI thực hiện: viết module Part 6; sửa KB JWT/HPA; thêm question-length histogram; sửa UTF-8 cho report; sửa Docker dependency path và Compose --no-deps; viết script tái chạy, workflow CI, câu trả lời và báo cáo.
- Kiểm tra do AI chạy: HTTP thực, checker nguyên bản Windows/Linux, Docker build/image size/stop, eval v1/v2/fixed, regression gate, Locust 1/3 instance, promtool, fault injection và ảnh trình duyệt. Số liệu lấy từ artifact nộp kèm.
- Các sửa chữa qua kiểm thử: .gitignore riêng Part 6 cho mount độc lập; bỏ giả định replica của lệnh compose run; chờ DNS/health trước benchmark; dùng Lua atomic cho rate limiter.
- Phần người dùng tự kiểm tra: chưa có xác nhận người dùng tự chạy hoặc giải thích code; không ghi nhận thay người dùng. Có thể tái chạy theo [LOCAL_RUN.md](LOCAL_RUN.md).
'''
    (ROOT / "MISSION_ANSWERS.md").write_text(mission, encoding="utf-8")
    print("Rendered MISSION_ANSWERS.md and BENCHMARK_REPORT.md from measured artifacts")


if __name__ == "__main__":
    main()
