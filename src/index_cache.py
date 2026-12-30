"""Bounded, public-code-only cache. Browser data is never deserialized as a database."""

import hashlib
import hmac
import os
import secrets
import shutil
import tempfile
import time
from array import array
from pathlib import Path

from .config import MODEL
from .graph import index_format

MAX_BYTES = 4 * 1024**2
KEY = os.environ.get("INDEX_CACHE_KEY", "").encode() or secrets.token_bytes(32)
# Only the single import worker accesses these snapshots.
snapshots = {}


def digest(text):
    return hashlib.sha256(text.encode()).digest()


def restore(url, data):
    if not data or len(data) < 36 or len(data) > MAX_BYTES:
        return {}
    payload = memoryview(data)[32:]
    if not hmac.compare_digest(data[:32], sign(url, payload)):
        return {}
    width = int.from_bytes(payload[:4], "little")
    stride = 32 + width * 4
    if not width or (len(payload) - 4) % stride:
        return {}
    return {
        bytes(payload[i : i + 32]): payload[i + 32 : i + stride]
        for i in range(4, len(payload), stride)
    }


def sign(url, payload):
    mac = hmac.new(
        KEY, ("tracegraph-v1\n" + MODEL + "\n" + url.lower()).encode(), "sha256"
    )
    mac.update(payload)
    return mac.digest()


class Embeddings:
    def __init__(self, url, previous):
        self.url = url
        self.previous = restore(url, previous)
        self.output = bytearray()
        self.reused = 0

    def predict(self, texts, predict):
        keys = [digest(t) for t in texts]
        missing = dict.fromkeys(k for k in keys if k not in self.previous)
        unique = {k: t for k, t in zip(keys, texts) if k in missing}
        if unique:
            for k, v in zip(unique, predict(MODEL, list(unique.values())), strict=True):
                self.previous[k] = array("f", v).tobytes()
        self.reused += len(keys) - len(unique)
        for k in keys:
            raw = self.previous[k]
            if not self.output:
                self.output.extend((len(raw) // 4).to_bytes(4, "little"))
            self.output.extend(k)
            self.output.extend(raw)
            yield array("f", bytes(raw)).tolist()

    def pack(self):
        return sign(self.url, self.output) + self.output


def prepare(url, data, folder):
    key = url.lower()
    now = time.monotonic()
    for name, entry in list(snapshots.items()):
        if now - entry[0] > 86400:
            snapshots.pop(name)[2].cleanup()
    fingerprint = (index_format(False), hashlib.sha256(data.getbuffer()).digest())
    old = snapshots.get(key)
    hit = bool(old and old[1] == fingerprint)
    if hit:
        shutil.copyfile(Path(old[2].name) / "code.db", folder / "code.db")
    return fingerprint, hit, old[3] if old else None


def save(url, fingerprint, folder, blob):
    # Called before the session is searchable, so no query cache is copied.
    key = url.lower()
    tmp = tempfile.TemporaryDirectory()
    shutil.copyfile(folder / "code.db", Path(tmp.name) / "code.db")
    if key in snapshots:
        snapshots.pop(key)[2].cleanup()
    while len(snapshots) >= 4:
        snapshots.pop(next(iter(snapshots)))[2].cleanup()
    snapshots[key] = (time.monotonic(), fingerprint, tmp, blob)
