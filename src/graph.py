import hashlib
import os
import sqlite3

from . import models
from .config import DATA, LIMIT, MODEL, RANK
from .parser import chunks, lexical, references


def connect(folder=DATA):
    folder.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(folder / "code.db", check_same_thread=False)
    db.row_factory = sqlite3.Row
    db.executescript("""
    CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT);
    CREATE TABLE IF NOT EXISTS files(path TEXT PRIMARY KEY,hash TEXT,lines INTEGER);
    CREATE TABLE IF NOT EXISTS chunks(id INTEGER PRIMARY KEY AUTOINCREMENT,path TEXT,symbol TEXT,name TEXT,start INTEGER,end INTEGER,body TEXT,tokens INTEGER,dirty INTEGER);
    CREATE INDEX IF NOT EXISTS sym ON chunks(symbol);
    CREATE INDEX IF NOT EXISTS short ON chunks(name);
    CREATE INDEX IF NOT EXISTS paths ON chunks(path);
    CREATE VIRTUAL TABLE IF NOT EXISTS search USING fts5(name,body);
    CREATE TRIGGER IF NOT EXISTS cleanup AFTER DELETE ON chunks BEGIN DELETE FROM search WHERE rowid=old.id; INSERT INTO stale VALUES(old.id); END;
    CREATE TABLE IF NOT EXISTS stale(id INTEGER);
    CREATE TABLE IF NOT EXISTS refs(path TEXT,src TEXT,kind TEXT,dst TEXT,alias TEXT);
    CREATE TABLE IF NOT EXISTS edges(src TEXT,dst TEXT,kind TEXT,confidence TEXT,PRIMARY KEY(src,dst,kind));
    CREATE INDEX IF NOT EXISTS incoming ON edges(dst);
    CREATE TABLE IF NOT EXISTS cache(hash TEXT PRIMARY KEY,response TEXT);
    """)
    return db


def meta(db, key):
    row = db.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row[0] if row else ""


def setmeta(db, key, value):
    db.execute("INSERT OR REPLACE INTO meta VALUES(?,?)", (key, value))


def rebuild(db):
    symbols = {r[0] for r in db.execute("SELECT DISTINCT symbol FROM chunks")}
    names = {}
    for s in sorted(symbols):
        names.setdefault(s.split(".")[-1], []).append(s)
    aliases = dict(db.execute("SELECT alias,dst FROM refs WHERE alias!=''"))
    db.execute("DELETE FROM edges")
    for src, kind, dst in db.execute("SELECT src,kind,dst FROM refs"):
        seen = set()
        while dst in aliases and dst not in seen:
            seen.add(dst)
            dst = aliases[dst]
        resolved = dst in symbols
        for target in [dst] if resolved else names.get(dst.split(".")[-1], [])[:3]:
            if src != target:
                db.execute(
                    "INSERT OR IGNORE INTO edges VALUES(?,?,?,?)",
                    (
                        src,
                        target,
                        kind,
                        "RESOLVED_STATIC" if resolved else "HEURISTIC_FALLBACK",
                    ),
                )


def index_format(fixed):
    return str((MODEL, RANK, LIMIT, fixed, 2))


def update(db, files, sha, label, fixed=False):
    old = dict(db.execute("SELECT path,hash FROM files"))
    fingerprint = index_format(fixed)
    reset = meta(db, "format") != fingerprint
    changed = 0
    with db:

        def remove(path):
            for table in ("files", "chunks", "refs"):
                db.execute(f"DELETE FROM {table} WHERE path=?", (path,))

        for path, digest, source in files:
            if old.pop(path, None) == digest and not reset:
                continue
            remove(path)
            changed += 1
            db.execute(
                "INSERT INTO files VALUES(?,?,?)",
                (path, digest, len(source.splitlines())),
            )
            for symbol, start, end, body in chunks(path, source, models.count, fixed):
                name = symbol.split(".")[-1]
                row = db.execute(
                    "INSERT INTO chunks VALUES(NULL,?,?,?,?,?,?,?,1)",
                    (path, symbol, name, start, end, body, models.count(body)),
                ).lastrowid
                db.execute(
                    "INSERT INTO search(rowid,name,body) VALUES(?,?,?)",
                    (row, lexical(symbol), lexical(body)),
                )
            db.executemany(
                "INSERT INTO refs VALUES(?,?,?,?,?)",
                ((path, *ref) for ref in references(path, source)),
            )
        for path in old:
            remove(path)
        if changed or old:
            rebuild(db)
            setmeta(db, "ready", "")
            db.execute("DELETE FROM cache")
        for k, v in (("format", fingerprint), ("commit", sha), ("repo", label)):
            setmeta(db, k, v)
    return {"changed": changed, "deleted": len(old)}


class Vectors:
    def __init__(self, folder=DATA, *, offline=False):
        from qdrant_client import QdrantClient

        url = None if offline else os.getenv("QDRANT_URL")
        self.client = (
            QdrantClient(url=url, api_key=os.getenv("QDRANT_API_KEY"))
            if url
            else QdrantClient(
                path=str(folder / "vectors"), force_disable_check_same_thread=True
            )
        )
        self.base_name = os.getenv("QDRANT_COLLECTION", "code") + "_" + folder.name
        self.name = self.base_name

    def use_snapshot(self, db):
        """Keep independent Render builds from overwriting the active collection."""
        digest = hashlib.sha256(meta(db, "format").encode())
        for row in db.execute("SELECT id,body FROM chunks ORDER BY id"):
            digest.update(row[0].to_bytes(8, "big"))
            digest.update(hashlib.sha256(row[1].encode()).digest())
        self.name = self.base_name + "_" + digest.hexdigest()[:16]

    def sync_snapshot(self, db):
        self.use_snapshot(db)
        expected = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
        if not expected:
            raise ValueError("Cannot publish an empty snapshot")
        if self.client.collection_exists(self.name):
            if self.client.count(self.name, exact=True).count == expected:
                with db:
                    db.execute("UPDATE chunks SET dirty=0")
                    setmeta(db, "ready", "1")
                return
        self.sync(db)
        if self.client.count(self.name, exact=True).count != expected:
            raise RuntimeError("Cloud index count does not match SQLite")

    def sync(self, db, progress=None, embeddings=None):
        from qdrant_client.models import Distance, PointStruct, VectorParams

        if not self.client.collection_exists(self.name):
            dim = (
                len(next(iter(embeddings.previous.values()))) // 4
                if embeddings and embeddings.previous
                else len(next(models.predict(MODEL, ["dimension"])))
            )
            self.client.create_collection(
                self.name,
                vectors_config=VectorParams(size=dim, distance=Distance.COSINE),
            )
            with db:
                db.execute("UPDATE chunks SET dirty=1")
                setmeta(db, "ready", "")
        stale = [r[0] for r in db.execute("SELECT id FROM stale")]
        if stale:
            self.client.delete(self.name, stale, wait=True)
            with db:
                db.execute("DELETE FROM stale")
        if progress:
            total = db.execute("SELECT count(*) FROM chunks WHERE dirty=1").fetchone()[
                0
            ]
            done = 0
            progress(done, total)
        while rows := db.execute(
            "SELECT id,body FROM chunks WHERE dirty=1 LIMIT 64"
        ).fetchall():
            texts = [r[1] for r in rows]
            vectors = (
                embeddings.predict(texts, models.predict)
                if embeddings
                else models.predict(MODEL, texts)
            )
            self.client.upsert(
                self.name,
                [
                    PointStruct(id=r[0], vector=v)
                    for r, v in zip(rows, vectors, strict=True)
                ],
                wait=True,
            )
            if progress:
                done += len(rows)
                progress(done, total)
            with db:
                db.executemany(
                    "UPDATE chunks SET dirty=0 WHERE id=?", [(r[0],) for r in rows]
                )
        with db:
            setmeta(db, "ready", "1")

    def search(self, q, n):
        vector = next(models.predict(MODEL, [q]))
        return [
            p.id
            for p in self.client.query_points(self.name, query=vector, limit=n).points
        ]
