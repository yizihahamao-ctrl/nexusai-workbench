"""生成独立于本机 .env 的容器配置，仅首次写入。"""
from pathlib import Path
import secrets

path = Path(__file__).resolve().parents[1] / ".env.docker"
if not path.exists():
    with path.open("x", encoding="utf-8") as f:
        f.write("POSTGRES_PASSWORD=" + secrets.token_hex(24) + "\nNEXUS_PORT=8080\n")
        f.write("DEEPSEEK_USER=\nDEEPSEEK_API_KEY=\nDEEPSEEK_MODEL=deepseek-flash\n")
    path.chmod(0o600)
print("Ready: docker compose --env-file .env.docker up -d --build --wait")

# Separate credentials for the optional cluster overlay, never read by local mode.
cluster_path = path.with_name(".env.cluster")
if not cluster_path.exists():
    with cluster_path.open("x", encoding="utf-8") as f:
        for key in ("SESSION_SECRET", "METRICS_TOKEN"):
            f.write(key + "=" + secrets.token_hex(32) + "\n")
    cluster_path.chmod(0o600)
