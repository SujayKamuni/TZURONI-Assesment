"""Explicit one-time download of public model files. No project data is sent."""

import hashlib
from pathlib import Path

import requests

from ..config import ROOT

MODELS = {
    "xlm": (
        "twitter-xlm-roberta-base-sentiment-ONNX",
        "3112e85dea04f0019bf01282916588e3c9dd9bc8",
    ),
    "distil": (
        "multilingual-sentiment-analysis-ONNX",
        "e7d38038c1188f43fa0d62aef03763c528f5ebb3",
    ),
}
CACHE = ROOT / "data/models"


def download(name):
    repo, rev = MODELS[name]
    base = f"https://huggingface.co/onnx-community/{repo}"
    folder = CACHE / rev
    folder.mkdir(parents=True, exist_ok=True)
    meta = requests.get(
        f"https://huggingface.co/api/models/onnx-community/{repo}/revision/{rev}?blobs=true",
        timeout=20,
    )
    meta.raise_for_status()
    files = {f["rfilename"]: f for f in meta.json()["siblings"]}
    for filename in ["config.json", "tokenizer.json", "onnx/model_quantized.onnx"]:
        target = folder / Path(filename).name
        info = files[filename]
        if target.exists() and target.stat().st_size == info["size"]:
            continue
        temp = target.with_suffix(".part")
        digest = hashlib.sha256()
        with requests.get(
            f"{base}/resolve/{rev}/{filename}", stream=True, timeout=90
        ) as response:
            if not response.ok:
                raise RuntimeError(f"{filename}: HTTP {response.status_code}")
            with temp.open("wb") as output:
                for block in response.iter_content(1024 * 1024):
                    output.write(block)
                    digest.update(block)
        if temp.stat().st_size != info["size"] or (
            "lfs" in info and digest.hexdigest() != info["lfs"]["sha256"]
        ):
            raise ValueError("Incomplete model download")
        temp.replace(target)
        print(name, filename, target.stat().st_size, flush=True)


if __name__ == "__main__":
    for model in MODELS:
        download(model)
