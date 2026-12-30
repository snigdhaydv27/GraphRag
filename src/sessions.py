"""Single-worker, time-limited repository sessions."""

import os
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from pathlib import Path
from types import SimpleNamespace

from fastapi import HTTPException

from . import index_cache, models
from .graph import Vectors, connect
from .import_repo import ImportFailure, canonical, download

jobs = {}
guard = threading.RLock()
running = threading.Lock()
TTL = 1800


def dispose(job):
    if job.vectors:
        job.vectors.client.close()
        job.vectors = None
    if job.db:
        job.db.close()
        job.db = None
    job.tmp.cleanup()


def expire():
    with guard:
        for key, job in list(jobs.items()):
            lifetime = 90 if job.status == "failed" else TTL
            if job.status != "building" and time.monotonic() - job.used > lifetime:
                dispose(jobs.pop(key))


def lookup(key):
    with guard:
        job = jobs.get(key)
        if not job:
            raise HTTPException(410, "Session expired. Analyze the repository again.")
        job.used = time.monotonic()
        return job


def build(job, browser=None):
    folder = Path(job.tmp.name)
    error = "Could not index this project within the free service limits. Try a smaller repository."
    try:
        data = download(job.url)
        fingerprint, hit, previous = index_cache.prepare(job.url, data, folder)
        job.cached = hit
        if not hit:
            parse_archive(job, folder, data, error)
        data.close()
        job.message = "Restoring matching vectors..."
        job.db = connect(folder)
        job.vectors = Vectors(folder, offline=True)
        embeddings = index_cache.Embeddings(job.url, previous or browser)

        def progress(done, total):
            job.message = (
                f"Indexing code · {done} / {total} · {embeddings.reused} reused"
            )

        job.vectors.sync(job.db, progress=progress, embeddings=embeddings)
        job.reused = embeddings.reused
        job.blob = embeddings.pack()
        if not hit:
            index_cache.save(job.url, fingerprint, folder, job.blob)
            models.unload()
        job.message = "Ready"
        job.status = "ready"
    except Exception as exc:
        dispose(job)
        job.message = str(exc) if isinstance(exc, ImportFailure) else error
        job.status = "failed"
    finally:
        job.used = time.monotonic()
        running.release()


def parse_archive(job, folder, data, error):
    archive = folder / "source.zip"
    archive.write_bytes(data.getbuffer())
    data.close()
    job.message = "Parsing Python and tracing dependencies..."
    env = {
        k: v
        for k, v in os.environ.items()
        if k
        in (
            "PATH",
            "SYSTEMROOT",
            "MODEL_DIR",
            "EMBED_MODEL",
            "RERANK_MODEL",
            "CHUNK_TOKENS",
            "LD_LIBRARY_PATH",
            "VIRTUAL_ENV",
        )
    }
    env.update(TOKENIZERS_PARALLELISM="false", PYTHON_DOTENV_DISABLED="1")
    with models.inference_lock:
        models.unload()
        result = subprocess.run(
            [sys.executable, "-m", "src.import_repo", str(folder), job.url],
            env=env,
            timeout=90,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
        )
    archive.unlink()
    if result.returncode:
        raise ImportFailure(result.stdout.decode().strip() or error)


def start(url, browser=None):
    url = canonical(url)
    with guard:
        expire()
        if (
            sum(j.status == "ready" for j in jobs.values()) >= 4
            or len(jobs) >= 20
            or not running.acquire(False)
        ):
            raise HTTPException(429, "Import capacity is busy. Please try again later.")
        key = secrets.token_urlsafe(32)
        try:
            job = SimpleNamespace(
                url=url,
                tmp=tempfile.TemporaryDirectory(),
                status="building",
                message="Downloading public repository...",
                used=time.monotonic(),
                db=None,
                vectors=None,
            )
            jobs[key] = job
            threading.Thread(target=build, args=(job, browser), daemon=True).start()
        except Exception:
            jobs.pop(key, None)
            running.release()
            raise
        return {"session": key}
