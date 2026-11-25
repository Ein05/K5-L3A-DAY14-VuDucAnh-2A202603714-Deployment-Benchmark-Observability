"""Build the actual Part 2 images, measure sizes, and smoke-test both containers."""
import json
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "reports"


def docker(*args):
    return subprocess.run(["docker", *args], cwd=ROOT, text=True, encoding="utf-8",
                          errors="replace", capture_output=True, check=True)


def http(url, body=None):
    req = urllib.request.Request(url, data=body,
        headers={"Content-Type": "application/json"})
    try:
        response = urllib.request.urlopen(req, timeout=10)
    except urllib.error.HTTPError as exc:
        response = exc
    with response:
        return {"status": response.status, "body": response.read().decode("utf-8")}


def main():
    OUT.mkdir(exist_ok=True)
    report = {"docker": json.loads(docker("info", "--format", "{{json .}}").stdout)}
    # Retain machine characteristics, not the daemon's full host metadata.
    report["docker"] = {k: report["docker"][k] for k in ("NCPU", "MemTotal", "ServerVersion", "OSType")}
    for kind, port in (("develop", 8010), ("production", 8011)):
        tag = f"k5-day14-part2-{kind}:local"
        build = docker("build", "-f", f"02-docker/{kind}/Dockerfile", "-t", tag, ".")
        (OUT / f"part2-{kind}-build.log").write_text(build.stdout + build.stderr, encoding="utf-8")
        size = int(docker("image", "inspect", "--format", "{{.Size}}", tag).stdout)
        name = f"k5-day14-part2-{kind}-smoke"
        docker("run", "-d", "--name", name, "-p", f"127.0.0.1:{port}:8000", tag)
        try:
            base = f"http://127.0.0.1:{port}"
            for _ in range(60):
                try:
                    response = http(base + "/ask?question=Hello", b"") if kind == "develop" else http(base + "/health")
                    if response["status"] == 200:
                        break
                except OSError:
                    pass
                time.sleep(0.5)
            else:
                raise RuntimeError(docker("logs", name).stdout)
            report[kind] = {"image": tag, "bytes": size, "mib": round(size / 1024**2, 2),
                            "http_response": response}
            print(kind, report[kind], flush=True)
        finally:
            docker("stop", name)
            docker("rm", name)
    report["reduction_pct"] = round((1 - report["production"]["bytes"] / report["develop"]["bytes"]) * 100, 2)
    (OUT / "docker-images.json").write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(report, indent=2, ensure_ascii=False), flush=True)


if __name__ == "__main__":
    main()
