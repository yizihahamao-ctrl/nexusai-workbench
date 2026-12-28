"""Download the optional local BGE pair scorer. No code from the model repo is run."""
from hashlib import sha256
from pathlib import Path
from tempfile import NamedTemporaryFile
import time
import httpx

REV = "280bcc27a84e0b898c251e06fddb25171bd9b101"
BASE = f"https://huggingface.co/Xenova/bge-reranker-base/resolve/{REV}/"
FILES = {
    "tokenizer.json": "48564c5c7d3fa64d85d95e65414a542385f88b0f128fd8d4163fd7a57f2be05c",
    "onnx/model_quantized.onnx": "dd98f3e67837d23210a6b7550c08cced4f61845b940ac45be3565840a10f3244"
}
dest = Path(__file__).resolve().parent / "weights" / "reranker"


def download(path, checksum):
    target = dest / Path(path).name
    if target.exists():
        from hashlib import file_digest
        with target.open('rb') as f:
            if file_digest(f, 'sha256').hexdigest() == checksum:
                return
    with NamedTemporaryFile(dir=dest, delete=False) as temp:
        tmp = Path(temp.name)
        try:
            with httpx.stream("GET", BASE+path+"?download=true", follow_redirects=True, timeout=120) as response:
                response.raise_for_status()
                digest = sha256()
                for chunk in response.iter_bytes(1024*1024):
                    digest.update(chunk)
                    temp.write(chunk)
            temp.close()
            if digest.hexdigest() != checksum:
                raise ValueError("Checksum mismatch")
            tmp.chmod(0o644)
            tmp.replace(target)
            print("Verified", path, flush=True)
        finally:
            temp.close()
            tmp.unlink(missing_ok=True)


if __name__ == "__main__":
    dest.mkdir(exist_ok=True, parents=True)
    for path, checksum in FILES.items():
        for attempt in range(3):
            try:
                download(path, checksum)
                break
            except (httpx.HTTPError, ValueError) as exc:
                print(path, type(exc).__name__, getattr(getattr(exc, 'response', None), 'status_code', ''), flush=True)
                if attempt == 2:
                    raise SystemExit(1)
                time.sleep(2)
