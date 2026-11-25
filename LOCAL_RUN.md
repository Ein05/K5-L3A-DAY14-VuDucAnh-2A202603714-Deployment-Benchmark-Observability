# Chạy bản hoàn thiện trên máy local

Phạm vi đã thống nhất: hoàn thiện bài local, bỏ qua Render/Railway và public URL. Chưa commit/push các thay đổi của lượt tiếp tục.

## Part 6

Từ gốc repo:

```powershell
cd 06-lab-complete
docker compose -p k5-day14-final up -d --build
curl.exe http://localhost:8000/health
curl.exe http://localhost:8000/ready
```

API nhận JSON tại `POST /ask`, header `X-API-Key: dev-key` khi dùng cấu hình Compose local mặc định. Đặt `AGENT_API_KEY` riêng trong `.env` cho môi trường thực. Không commit `.env`.

## Benchmark và observability

```powershell
cd 06-lab-complete/benchmark-observability/production
docker compose -p k5-day14-observability up -d --build
```

| Thành phần | Địa chỉ |
|---|---|
| Agent | http://localhost:8080, key demo `day14-lab-key` |
| Grafana | http://localhost:3000/d/day14-agent-overview |
| Prometheus | http://localhost:9090/alerts |
| Jaeger | http://localhost:16686 |
| Locust | http://localhost:8089 |

Chạy benchmark từ gốc repo:

```powershell
python scripts/run_scaling_benchmark.py --replicas 1
python scripts/run_scaling_benchmark.py --replicas 3
```

Script chờ Docker DNS cập nhật, xác nhận số replica trước/sau và dùng `run --no-deps`. Nếu bỏ `--no-deps`, Compose có thể đưa service phụ thuộc về `deploy.replicas: 2`, làm phép so sánh 1/3 instance sai.

## Tái chạy kiểm thử

Cài dependency trong virtualenv của riêng lab:

```powershell
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r 06-lab-complete/requirements.txt -r 06-lab-complete/benchmark-observability/develop/requirements.txt playwright
$env:PYTHONIOENCODING='utf-8'
.\.venv\Scripts\python.exe scripts/collect_exercises.py
.\.venv\Scripts\python.exe scripts/verify_readiness.py
.\.venv\Scripts\python.exe scripts/collect_docker_exercises.py
.\.venv\Scripts\python.exe scripts/run_chaos.py
.\.venv\Scripts\python.exe scripts/build_reports.py
```

Chụp ảnh sử dụng Edge headless đã cài trên Windows. `run_chaos.py` tạo tải, tăng lỗi lên 20%, sau đó tăng xác suất chậm lên 30%, ghi thời gian alert firing, chụp ảnh và khôi phục cấu hình mặc định. Thời gian này phụ thuộc chu kỳ scrape/evaluation và cửa sổ `rate()`; dùng `reports/chaos.json` để đọc kết quả thật.

`verify_readiness.py` giữ nguyên checker: Windows chạy đầy đủ Docker (40/40 checks có thể chạy); container Linux chạy `--skip-docker` để xác minh POSIX SIGTERM (37/37 checks). Source mount read-only, không gắn Docker socket. Tổng hợp trong `reports/production-readiness-summary.json`; đây không phải một lần chạy chính thức in `PASS 12/12`. Workflow `production-readiness` chạy nguyên checker đầy đủ trên Ubuntu khi repo được push sau này; hiện chưa chạy workflow trên GitHub.

## Dừng stack

Chạy từ thư mục Compose tương ứng:

```powershell
docker compose -p k5-day14-final stop
docker compose -p k5-day14-observability stop
```

Giữ container đã dừng để có thể khởi động lại. JSON/CSV và ảnh nằm trong repo, không phụ thuộc container đang chạy. Báo cáo chính: [MISSION_ANSWERS.md](MISSION_ANSWERS.md), [BENCHMARK_REPORT.md](BENCHMARK_REPORT.md), [DEPLOYMENT.md](DEPLOYMENT.md).
