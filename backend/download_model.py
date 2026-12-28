from pathlib import Path
import httpx

dest = Path(__file__).resolve().parent / "weights"
dest.mkdir(exist_ok=True)
base = "https://huggingface.co/Xenova/bge-small-zh-v1.5/resolve/75c43b069aac4d136ba6bc1122f995fedcfd2781/"
for file in ["tokenizer.json", "onnx/model_quantized.onnx"]:
    target = dest / Path(file).name
    with httpx.stream("GET", base + file, follow_redirects=True, timeout=120) as response:
        response.raise_for_status()
        temp = target.with_suffix(".part")
        with temp.open("wb") as output:
            for chunk in response.iter_bytes():
                output.write(chunk)
        temp.replace(target)
        print(target.name, target.stat().st_size)
