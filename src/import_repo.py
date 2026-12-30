"""Bounded imports of public GitHub snapshots. Never extract or execute repo files."""

import io
import re
import stat
import sys
import time
import zipfile
from pathlib import Path

import httpx

from .graph import connect, update
from .ingest import allowed, record

MAX_ARCHIVE = 8 * 1024**2
MAX_SOURCE = 1024**2
MAX_FILES = 250
MAX_CHUNKS = 2500


class ImportFailure(Exception):
    pass


def canonical(url):
    url = url.strip().rstrip("/").removesuffix(".git")
    if not re.fullmatch(
        r"https://github\.com/[a-zA-Z0-9-]{1,39}/[a-zA-Z0-9_.-]{1,100}", url
    ) or url.endswith(("/.", "/..")):
        raise ImportFailure("Use a public https://github.com/owner/repository URL.")
    return url


def download(url):
    slug = canonical(url).removeprefix("https://github.com/")
    data = io.BytesIO()
    start = time.monotonic()
    with httpx.stream(
        "GET",
        f"https://codeload.github.com/{slug}/zip/HEAD",
        timeout=15,
        follow_redirects=False,
        headers={"Accept-Encoding": "identity"},
    ) as response:
        if response.status_code != 200:
            raise ImportFailure(
                "Cannot download this repository. Check that it is public, non-empty and spelled correctly."
            )
        for block in response.iter_raw(65536):
            if data.tell() + len(block) > MAX_ARCHIVE:
                raise ImportFailure(
                    "GitHub archive exceeds 8 MiB. Try a smaller repository."
                )
            if time.monotonic() - start > 45:
                raise ImportFailure("Download timed out. Try again later.")
            data.write(block)
    return data


def sources(archive):
    seen = set()
    size = 0
    for entry in archive.infolist():
        path = entry.filename.partition("/")[2]
        if (
            entry.is_dir()
            or stat.S_ISLNK(entry.external_attr >> 16)
            or not path.endswith(".py")
            or not allowed(path)
        ):
            continue
        if (
            len(path) > 240
            or not path.isprintable()
            or "\\" in path
            or any(p in ("", ".", "..") for p in path.split("/"))
            or path in seen
        ):
            raise ImportFailure("Unsupported Python file path.")
        seen.add(path)
        size += entry.file_size
        if len(seen) > MAX_FILES or size > MAX_SOURCE or entry.file_size > 256 * 1024:
            raise ImportFailure(
                "Limit exceeded. Use up to 250 Python files, 1 MiB total and 256 KiB per file."
            )
        source = archive.read(entry)
        if any(len(line) > 8192 for line in source.splitlines()):
            raise ImportFailure("A Python source line exceeds 8 KiB.")
        yield record(path, source)
    if not seen:
        raise ImportFailure("No supported Python files found in this repository.")
    # Keep a bounded introduction for questions about the project as a whole.
    for entry in archive.infolist():
        path = entry.filename.partition("/")[2]
        if (
            path.lower() in {"readme.md", "readme.rst", "readme.txt", "readme"}
            and not stat.S_ISLNK(entry.external_attr >> 16)
            and entry.file_size <= 256 * 1024
        ):
            intro = b"\n".join(archive.read(entry).splitlines()[:32])[:8192]
            if intro.strip():
                yield record(path, intro)
            break


def parse(folder, url):
    if sys.platform == "linux":
        import resource

        resource.setrlimit(resource.RLIMIT_AS, (256 * 1024**2,) * 2)
        resource.setrlimit(resource.RLIMIT_FSIZE, (48 * 1024**2,) * 2)
    folder = Path(folder)
    with zipfile.ZipFile(io.BytesIO((folder / "source.zip").read_bytes())) as archive:
        db = connect(folder)
        try:
            update(db, sources(archive), archive.comment.decode("ascii"), url)
            count = db.execute("SELECT count(*) FROM chunks").fetchone()[0]
            if not count or count > MAX_CHUNKS:
                raise ImportFailure(
                    "Use a non-empty project with up to 2,500 code chunks."
                )
        finally:
            db.close()


if __name__ == "__main__":
    try:
        parse(*sys.argv[1:])
    except ImportFailure as error:
        print(error)
        sys.exit(1)
