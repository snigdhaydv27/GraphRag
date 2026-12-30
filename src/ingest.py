import argparse
import hashlib
import math
import os
import re
import subprocess
import tempfile
from collections import Counter
from pathlib import Path

from .config import DATA, SIZE
from .graph import Vectors, connect, update

URL = re.compile(r"https://github\.com/[A-Za-z0-9_-]+/(?!\.{1,2}$)[A-Za-z0-9_.-]+")
TOKEN = re.compile(r"[\w+/=-]{24,}")
SECRET = re.compile(
    r"""(?i)((?:password|passwd|secret|token|api[_-]?key|authorization)["']?[ \t]*[:=][ \t]*[rubf]*)(["'])(?:\\.|(?!\2)[^\r\n])*\2|(?:gh[pousr]_|sk-|AIza|AKIA)[\w-]{10,}"""
)


def redact(text):
    def mask(m):
        value = m[0]
        entropy = -sum(
            (n / len(value)) * math.log2(n / len(value))
            for n in Counter(value).values()
        )
        return "[REDACTED]" if entropy >= 4.3 else value

    text = re.sub(
        r"(?s)-----BEGIN [^\n]*PRIVATE KEY-----.*?(?:-----END [^\n]*PRIVATE KEY-----|\Z)",
        lambda m: "[REDACTED]" + "\n" * m[0].count("\n"),
        text,
    )
    return TOKEN.sub(
        mask,
        SECRET.sub(
            lambda m: m[1] + m[2] + "[REDACTED]" + m[2] if m[1] else "[REDACTED]", text
        ),
    )


def allowed(path):
    p = Path(path)
    return (
        not any(
            x.startswith(".")
            or x in {"__pycache__", "venv", "node_modules", "dist", "build", "vendor"}
            for x in p.parts
        )
        and (p.suffix in {".py", ".yaml", ".yml"} or p.name == "pyproject.toml")
        and not re.search(r"(?i)(credentials|private[_-]?key|secrets?\.)", p.name)
    )


def record(path, data):
    source = data.decode("utf8", errors="replace")
    clean = redact(source)
    if not path.endswith(".py"):
        clean = re.sub(
            r"(?im)^([ \t]*[\w-]*(?:password|token|secret|api[_-]?key)[ \t]*[:=]).*$",
            r"\1 [REDACTED]",
            clean,
        )
    digest = hashlib.sha256(data)
    if source != clean:
        digest.update(clean.encode())
    return path, digest.hexdigest(), clean


def local(root):
    root = root.resolve(strict=True)
    total = 0
    if not root.is_dir():
        raise NotADirectoryError(root)

    def fail(error):
        raise error

    for base, dirs, names in os.walk(root, onerror=fail):
        dirs[:] = sorted(
            d
            for d in dirs
            if allowed(d + "/x.py")
            and not (Path(base) / d).is_symlink()
            and not getattr(Path(base) / d, "is_junction", lambda: False)()
        )
        for name in sorted(names):
            file = Path(base) / name
            path = file.relative_to(root).as_posix()
            if (
                not allowed(path)
                or file.is_symlink()
                or not file.is_file()
                or not file.resolve().is_relative_to(root)
            ):
                continue
            total += file.stat().st_size
            if total > SIZE:
                raise ValueError("Repository exceeds size limit")
            yield record(path, file.read_bytes())


def git(folder, *args):
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
    env.update(
        GIT_CONFIG_NOSYSTEM="1",
        GIT_CONFIG_GLOBAL=os.devnull,
        GIT_TERMINAL_PROMPT="0",
        GIT_ALLOW_PROTOCOL="https",
    )
    return subprocess.check_output(
        [
            "git",
            "-c",
            "core.hooksPath=" + os.devnull,
            "-c",
            "http.followRedirects=false",
            "-c",
            "credential.helper=",
            *args,
        ],
        cwd=folder,
        env=env,
        timeout=120,
        stderr=subprocess.DEVNULL,
    )


def tracked(root, db, sha):
    from .graph import index_format, meta

    prev = meta(db, "commit")
    unchanged = {}
    if (
        prev
        and meta(db, "repo") == str(root)
        and meta(db, "format") == index_format(False)
    ):
        try:
            diff = (
                git(root, "diff", "--no-renames", "--name-only", "-z", prev, sha)
                .decode()
                .split("\0")
            )
            unchanged = dict(db.execute("SELECT path,hash FROM files"))
            for path in diff:
                unchanged.pop(path, None)
        except subprocess.CalledProcessError:
            pass
    total = 0
    for entry in git(root, "ls-tree", "-rlz", sha).split(b"\0"):
        if not entry:
            continue
        info, path = entry.decode().split("\t", 1)
        mode, kind, oid, size = info.split()
        if mode not in ("100644", "100755"):
            continue
        total += int(size)
        if total > SIZE:
            raise ValueError("Repository exceeds size limit")
        if not allowed(path):
            continue
        if path in unchanged:
            yield path, unchanged[path], None
        else:
            yield record(path, git(root, "cat-file", "blob", oid))


def main():
    p = argparse.ArgumentParser()
    group = p.add_mutually_exclusive_group(required=True)
    group.add_argument("--path", type=Path)
    group.add_argument("--repo-url")
    p.add_argument("--committed", action="store_true")
    p.add_argument("--lexical", action="store_true")
    args = p.parse_args()
    db = connect(DATA)
    with tempfile.TemporaryDirectory() as tmp:
        if args.repo_url:
            if not URL.fullmatch(args.repo_url):
                p.error("Expected https://github.com/owner/repo")
            git(
                tmp,
                "clone",
                "--no-checkout",
                "--depth",
                "1",
                "--single-branch",
                "--no-tags",
                "--",
                args.repo_url,
                "repo",
            )
            root = Path(tmp) / "repo"
        else:
            root = args.path.resolve(strict=True)
        sha = ""
        if args.repo_url or args.committed:
            sha = git(root, "rev-parse", "HEAD").decode().strip()
            files = tracked(root, db, sha)
        else:
            files = local(root)
        print(update(db, files, sha, args.repo_url or str(root)), flush=True)
    # Existing Render builds pass --lexical for the no-cloud branch.
    embedded = os.getenv("EMBEDDED_DEMO") == "1"
    if embedded or not args.lexical:
        vectors = Vectors(offline=embedded)
        try:
            vectors.sync(db)
            if embedded:
                expected = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
                if not expected or vectors.client.count(vectors.name).count != expected:
                    raise RuntimeError("Incomplete embedded Qdrant index")
                print("Verified embedded vectors:", expected, flush=True)
        finally:
            vectors.client.close()
    print(
        dict(db.execute("SELECT count(*) files,sum(lines) lines FROM files").fetchone())
    )


if __name__ == "__main__":
    main()
