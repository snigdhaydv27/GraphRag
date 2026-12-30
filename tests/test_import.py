import io
import time
import zipfile
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from src import api, graph, import_repo, sessions


@pytest.mark.parametrize(
    "url",
    [
        "http://github.com/a/b",
        "https://github.com.evil.test/a/b",
        "https://github.com/a/..",
        "https://github.com/a/b/tree/main",
        "https://github.com/a/b?x=1",
        "https://github.com/a/b%2Fc",
    ],
)
def test_invalid_urls(url):
    with pytest.raises(import_repo.ImportFailure):
        import_repo.canonical(url)


def archive(path):
    data = io.BytesIO()
    with zipfile.ZipFile(data, "w") as z:
        z.writestr("repo-main/" + path, "def greeting(): return 42\n")
        z.writestr("repo-main/.env", "IGNORED")
    return data


def test_archive_filters(monkeypatch):
    with zipfile.ZipFile(archive("module.py")) as z:
        assert [r[0] for r in import_repo.sources(z)] == ["module.py"]
        monkeypatch.setattr(import_repo, "MAX_SOURCE", 4)
        with pytest.raises(import_repo.ImportFailure, match="Limit"):
            list(import_repo.sources(z))
    with zipfile.ZipFile(archive("readme.md")) as z:
        with pytest.raises(import_repo.ImportFailure, match="No supported"):
            list(import_repo.sources(z))


def test_session_isolation(monkeypatch):
    monkeypatch.setattr(sessions, "jobs", {})
    monkeypatch.setattr(graph.models, "count", len)
    monkeypatch.setattr(
        graph.models, "predict", lambda model, texts: ([1.0, 0.0] for _ in texts)
    )
    monkeypatch.setattr(
        sessions, "download", lambda url: archive(url.split("/")[-1] + ".py")
    )

    def parsed(args, **kwargs):
        folder, url = args[-2:]
        db = graph.connect(sessions.Path(folder))
        with zipfile.ZipFile(sessions.Path(folder) / "source.zip") as z:
            graph.update(db, import_repo.sources(z), "abc", url)
        db.close()
        return SimpleNamespace(returncode=0)

    monkeypatch.setattr(
        sessions, "subprocess", SimpleNamespace(run=parsed, PIPE=-1, DEVNULL=-3)
    )
    client = TestClient(api.app)
    keys = []
    for repo in ("alpha", "beta"):
        response = client.post(
            "/api/import", json={"url": f"https://github.com/example/{repo}.git"}
        )
        headers = {"X-Session": response.json()["session"]}
        keys.append(headers)
        for _ in range(300):
            result = client.get("/api/index", headers=headers).json()
            if result["status"] != "building":
                break
            time.sleep(0.02)
        assert result["repo"] == "example/" + repo and result["dense"]
    for headers, repo in zip(keys, ("alpha", "beta"), strict=True):
        result = client.post(
            "/api/search", headers=headers, json={"question": "greeting"}
        ).json()
        assert {e["path"] for e in result["evidence"]} == {repo + ".py"}
    assert client.post("/api/close", headers=keys[0]).status_code == 200
    assert client.get("/api/index", headers=keys[0]).status_code == 410
    sessions.lookup(keys[1]["X-Session"]).used -= sessions.TTL + 1
    sessions.expire()
    assert not sessions.jobs


def test_readme_introduction_is_bounded():
    data = archive("main.py")
    with zipfile.ZipFile(data, "a") as z:
        z.writestr("repo-main/README.md", "Example project\n" * 100)
    with zipfile.ZipFile(data) as z:
        files = list(import_repo.sources(z))
    assert files[-1][0] == "README.md"
    assert len(files[-1][2].splitlines()) == 32
