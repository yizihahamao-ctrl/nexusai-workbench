"""Display authenticated snapshots without putting the token on a command line."""
import argparse
import json
import os
from pathlib import Path
import time
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.parse import urlsplit
from urllib.error import URLError


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args):
        return None


def report(data):
    workers = data["workers"]
    lines = [f"Workers {len(workers)}  Active {data['active']}",
             "WORKER            ACTIVE  SAMPLES  P95(ms)  LIMITED  5XX  INCOMPLETE"]
    for name, info in sorted(workers.items()):
        counts = info["counts"]
        errors = sum(v for k, v in counts.items() if k.endswith(".5xx"))
        latency = info["work_p95_ms"]
        lines.append(f"{name:16}  {info['active']:6}  {info['samples']:7}  "
                     f"{str(latency if latency is not None else '-'):>7}  "
                     f"{counts.get('limited', 0):7}  {errors:3}  {counts.get('incomplete', 0):10}")
    return "\n".join(lines)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8080")
    parser.add_argument("--watch", action="store_true")
    args = parser.parse_args()
    parsed = urlsplit(args.url)
    local = parsed.hostname in ("127.0.0.1", "localhost")
    if not parsed.hostname or parsed.username or not (parsed.scheme == "https" or
                                                       (local and parsed.scheme == "http")):
        parser.error("Expected an HTTPS URL or a local HTTP URL")
    token = os.getenv("METRICS_TOKEN")
    env = Path(__file__).resolve().parents[1] / ".env.cluster"
    if local and not token and env.exists():
        token = next((s.partition("=")[2] for s in env.read_text().splitlines()
                      if s.startswith("METRICS_TOKEN=")), None)
    if not token:
        parser.error("Set METRICS_TOKEN")
    request = Request(args.url.rstrip("/") + "/api/metrics", headers={"Authorization": "Bearer " + token})
    opener = build_opener(NoRedirect())
    while True:
        try:
            with opener.open(request, timeout=8) as response:
                print(report(json.load(response)), flush=True)
        except (URLError, TimeoutError, ValueError, KeyError) as exc:
            raise SystemExit(f"Monitoring unavailable ({type(exc).__name__})")
        if not args.watch:
            break
        time.sleep(5)
