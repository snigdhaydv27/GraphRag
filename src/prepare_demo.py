"""Build the public demo from a pinned Git tree in an isolated index directory."""

import os
import tempfile
from pathlib import Path
from urllib.parse import urlparse

from .config import DATA
from .graph import Vectors, connect, update
from .ingest import git, tracked


def main():
    url = urlparse(os.environ["QDRANT_URL"])
    if (
        url.scheme != "https"
        or not (url.hostname or "").endswith(".cloud.qdrant.io")
        or url.username
        or url.password
        or not os.getenv("QDRANT_API_KEY")
    ):
        raise RuntimeError("Set a Qdrant Cloud HTTPS endpoint and database API key")
    if (
        os.getenv("HOSTED_DEMO") != "1"
        or DATA.resolve() == Path(".data/index").resolve()
    ):
        raise RuntimeError("Use HOSTED_DEMO=1 and a separate INDEX_DIR")
    repo = "https://github.com/encode/httpx"
    commit = "26d48e0634e6ee9cdc0533996db289ce4b430177"
    DATA.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=DATA) as tmp:
        root = Path(tmp) / "repo"
        git(
            tmp,
            "clone",
            "--depth",
            "1",
            "--no-checkout",
            "--branch",
            "0.28.1",
            "--",
            repo,
            "repo",
        )
        if git(root, "rev-parse", "HEAD").decode().strip() != commit:
            raise RuntimeError("Unexpected HTTPX commit")
        db = connect(Path(tmp))
        vectors = Vectors()
        try:
            update(db, tracked(root, db, commit), commit, repo)
            vectors.sync_snapshot(db)
            print("Verified cloud snapshot", vectors.name, flush=True)
        finally:
            vectors.client.close()
            db.close()
        (Path(tmp) / "code.db").replace(DATA / "code.db")


if __name__ == "__main__":
    main()
