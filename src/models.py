import ctypes
import hashlib
import json
import os
import shutil
import sys
import threading
from functools import lru_cache
from pathlib import Path
from urllib.request import urlopen

from .config import MODEL, RANK

ROOT = Path(os.getenv("MODEL_DIR", ".data/models"))
FILE = "model_quantized.onnx"
inference_lock = threading.RLock()
trim = (
    getattr(ctypes.CDLL(None), "malloc_trim", None) if sys.platform == "linux" else None
)
resident = None
serving = False


def unload():
    global resident
    with inference_lock:
        session.cache_clear()
        resident = None
        if trim:
            trim(0)


@lru_cache
def tokenizer(model):
    from tokenizers import Tokenizer

    t = Tokenizer.from_file(str(ROOT / model / "tokenizer.json"))
    t.no_truncation()
    t.no_padding()
    return t


@lru_cache(maxsize=512)
def count(text):
    return max(
        len(tokenizer(m).encode(text, add_special_tokens=False).ids)
        for m in (MODEL, RANK)
    )


@lru_cache
def session(model):
    import onnxruntime as ort

    options = ort.SessionOptions()
    options.intra_op_num_threads = int(os.getenv("CPU_THREADS", "4"))
    if os.getenv("LOW_MEMORY") == "1":
        options.enable_cpu_mem_arena = False
        options.enable_mem_pattern = False
    return ort.InferenceSession(
        str(ROOT / model / FILE), options, providers=["CPUExecutionProvider"]
    )


def predict(model, texts, query=None):
    global resident
    if serving and os.getenv("LOW_MEMORY") == "1":
        for text in texts:
            with inference_lock:
                if resident != model:
                    unload()
                    resident = model
                result = list(_predict(model, [text], query))
                if trim:
                    trim(0)
            yield from result
        return
    yield from _predict(model, texts, query)


def _predict(model, texts, query):
    import numpy as np

    t = tokenizer(model)
    engine = session(model)
    batch_size = int(os.getenv("ONNX_BATCH_SIZE", "8"))
    for offset in range(0, len(texts), batch_size):
        batch = texts[offset : offset + batch_size]
        enc = t.encode_batch([(query, x) for x in batch] if query else batch)
        width = max(len(e.ids) for e in enc)
        if width > 512:
            raise ValueError("Model input exceeds 512 tokens")
        for e in enc:
            e.pad(width, pad_id=t.token_to_id("<pad>") or 0)
        inputs = {
            "input_ids": [e.ids for e in enc],
            "attention_mask": [e.attention_mask for e in enc],
            "token_type_ids": [e.type_ids for e in enc],
        }
        result = engine.run(
            None,
            {
                x.name: np.array(inputs[x.name], dtype=np.int64)
                for x in engine.get_inputs()
            },
        )[0]
        if query:
            yield from result.reshape(-1).tolist()
        else:
            for vector in result[:, 0, :]:
                yield (vector / np.linalg.norm(vector)).tolist()


if __name__ == "__main__":
    checksums = json.loads(Path(__file__).with_name("model_checksums.json").read_text())
    for model in (MODEL, RANK):
        folder = ROOT / model
        folder.mkdir(parents=True, exist_ok=True)
        for remote in ("tokenizer.json", "onnx/" + FILE):
            dest = folder / Path(remote).name
            expected = checksums.get(model, {}).get(dest.name)
            if dest.exists():
                with dest.open("rb") as stream:
                    if (
                        not expected
                        or hashlib.file_digest(stream, "sha256").hexdigest() == expected
                    ):
                        continue
            with (
                urlopen(
                    f"https://huggingface.co/{model}/resolve/main/{remote}", timeout=120
                ) as resp,
                dest.with_suffix(".part").open("wb") as out,
            ):
                shutil.copyfileobj(resp, out)
            with Path(out.name).open("rb") as stream:
                if (
                    expected
                    and hashlib.file_digest(stream, "sha256").hexdigest() != expected
                ):
                    raise ValueError(f"Unexpected model checksum for {dest}")
            Path(out.name).replace(dest)
        session(model)
