import pytest

from src import crag, graph
from src.ingest import URL, local, record, redact
from src.parser import chunks, lexical
from src.retriever import neighbors, retrieve
from src.verifier import verify


@pytest.fixture
def db(tmp_path, monkeypatch):
    monkeypatch.setattr(graph.models, "count", lambda x: len(x.split()))
    d = graph.connect(tmp_path)
    graph.update(
        d,
        [
            record("utils.py", b"def normalize(value):\n    return value.strip()\n"),
            record(
                "main.py",
                b"from utils import normalize as clean\n\ndef process(data):\n    return clean(data)\n",
            ),
        ],
        "abc",
        "demo",
    )
    yield d
    d.close()


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",
        "https://github.com@evil.org/a/b",
        "https://github.com/a/b?next=x",
        "https://github.com/a/..",
        "file:///tmp/repo",
        "https://github.com/a/b/c",
    ],
)
def test_reject(url):
    assert not URL.fullmatch(url)


def test_secret(tmp_path):
    assert URL.fullmatch("https://github.com/org/project.git")
    assert "swordfish" not in redact('password = "swordfish"')
    assert "A5f" not in redact("A5fB6xY7zM9uQ2wT8iP3hZ4jK0d")
    (tmp_path / ".env").write_text("abc")
    (tmp_path / "good.py").write_text("pass")
    assert [r[0] for r in local(tmp_path)] == ["good.py"]


def test_fts_and_edges(db):
    assert "http server" in lexical("HTTPServer")
    assert ("utils.normalize", "CALLS", "RESOLVED_STATIC") in [
        tuple(r) for r in db.execute("SELECT dst,kind,confidence FROM edges")
    ]
    assert not list(neighbors(db, "main.process", cap=0))
    pack = retrieve(db, "process")
    assert pack[0]["symbol"] == "main.process"
    assert any(r["symbol"] == "utils.normalize" for r in pack)
    assert not retrieve(db, "process", budget=1)


def test_incremental(db):
    item = record("utils.py", b"def normalize(value):\n    return value.strip()\n")
    before = db.execute("SELECT id FROM chunks WHERE path='utils.py'").fetchone()[0]
    assert graph.update(db, [item], "def", "demo") == {"changed": 0, "deleted": 1}
    assert db.execute("SELECT id FROM chunks").fetchone()[0] == before
    assert not retrieve(db, "process")
    assert (
        graph.update(db, [record("utils.py", b"def other(): pass")], "ghi", "demo")[
            "changed"
        ]
        == 1
    )
    assert not retrieve(db, "normalize")


def test_bounds():
    code = (
        "class Worker:\n    def run(self):\n"
        + "        x = 1\n" * 500
        + "        return x\n"
    )
    rows = list(chunks("a.py", code, len))
    assert len(rows) > 5 and max(len(r[-1]) for r in rows) <= 450
    assert all("return x" not in r[-1] for r in rows if r[0] == "a.Worker")


def test_verification(db):
    pack = retrieve(db, "process")

    def ok(cite):
        return verify(
            db, crag.Claim(text="Runs", citation=cite, symbol="main.process"), pack
        )

    assert ok("[main.py:3-4]")
    for bad in [
        "[main.py:4-4]",
        "[main.py:0-3]",
        "[main.py:3-5]",
        "[x.py:3-4]",
        "[main.py:1-4]",
        "[main.py:4-3]",
    ]:
        assert not ok(bad)


def test_correction(db, monkeypatch):
    searches = []

    def search(d, q, *args):
        searches.append(q)
        return retrieve(d, q)

    monkeypatch.setattr(crag, "retrieve", search)

    def judge(d, q, pack, attempt):
        if not attempt:
            return crag.Grade(status="NEEDS_REFORMULATION", rewrite="process")
        return crag.Grade(
            status="SUFFICIENT",
            claims=[
                crag.Claim(
                    text="Runs", symbol="main.process", citation=f"[main.py:3-{n}]"
                )
                for n in (4, 99)
            ],
        )

    result = crag.answer(db, "normalize", None, judge=judge)
    assert searches == ["normalize", "process"]
    assert (
        result["valid"] == 1 and result["total"] == 2 and "99" not in result["answer"]
    )
    assert (
        crag.answer(
            db, "normalize", None, judge=lambda *args: crag.Grade(status="INSUFFICIENT")
        )["status"]
        == "INSUFFICIENT"
    )


def test_api(db, monkeypatch):
    from fastapi.testclient import TestClient

    from src import api

    monkeypatch.setattr(api, "connect", lambda: db)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    with TestClient(api.app) as client:
        assert client.get("/healthz").json() == {"status": "ok"}
        assert client.get("/").status_code == 200
        assert client.get("/api/index").json()["files"] == 2
        assert client.post("/api/search", json={"question": "process"}).json()[
            "evidence"
        ]
        assert (
            client.post(
                "/api/search", json={"question": "process", "generate": True}
            ).status_code
            == 409
        )
