# Deployment Information

## Phạm vi

Theo yêu cầu ngày 26/11/2026, bỏ qua Render/Railway và public URL. Không tạo service cloud, không có ảnh dashboard cloud và không xác nhận bất kỳ URL cloud nào.

## Local deployment

Ứng dụng Part 6 dùng Docker Compose với agent hai worker và Redis có AOF/volume lưu state. Từ `06-lab-complete/`:

```bash
docker compose -p k5-day14-final up -d --build
```

Base URL: `http://localhost:8000`. Bốn lệnh kiểm tra (Bash):

```bash
BASE=http://localhost:8000
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/health"
curl -sS -o /dev/null -w '%{http_code}\n' "$BASE/ready"
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -d '{"question":"Hello"}'
curl -sS -o /dev/null -w '%{http_code}\n' -X POST "$BASE/ask" -H 'Content-Type: application/json' -H "X-API-Key: $AGENT_API_KEY" -d '{"question":"Hello"}'
```

Kết quả kiểm thử HTTP thật: xem [reports/local-deployment.json](reports/local-deployment.json). API key chỉ truyền qua môi trường; file report không chứa giá trị key.

## Cấu hình

| Biến | Vai trò |
|---|---|
| PORT | Cổng do môi trường cung cấp, mặc định 8000 |
| ENVIRONMENT | development/staging/production, namespace state Redis |
| AGENT_API_KEY | Xác thực header X-API-Key |
| REDIS_URL | Redis dùng chung giữa worker và instance |
| RATE_LIMIT_PER_MINUTE | Số request trong cửa sổ 60 giây |
| DAILY_BUDGET_USD | Giới hạn chi phí LLM mỗi ngày UTC |

Mẫu nằm trong `06-lab-complete/.env.example`. Image runtime dùng user non-root, base slim, HEALTHCHECK và exec uvicorn theo PORT. `railway.toml` được chuẩn bị sẵn trong lượt trước; triển khai lên nền tảng được bỏ qua.

## Bằng chứng local

- [Checker Windows/Docker](reports/production-readiness-windows.txt).
- [Checker POSIX trong Linux](reports/production-readiness-linux.txt).
- [Tổng hợp giới hạn môi trường](reports/production-readiness-summary.json).
- [Ảnh observability](screenshots/): Grafana, slow trace, error trace, Prometheus alerts. Đây là ảnh local, không phải ảnh cloud.
