import re

CITE = re.compile(r"\[([^\[\]\r\n:]+):([0-9]{1,8})-([0-9]{1,8})\]")


def verify(db, claim, pack):
    match = CITE.fullmatch(claim.citation)
    if not match or not claim.text.strip() or re.search(r"[\[\]]", claim.text):
        return False
    path, a, b = match.groups()
    lo, hi = int(a), int(b)
    row = db.execute("SELECT lines FROM files WHERE path=?", (path,)).fetchone()
    if not row or not 1 <= lo <= hi <= row[0]:
        return False
    for r in pack:
        if path != r["path"] or not r["start"] <= lo <= hi <= r["end"]:
            continue
        if claim.symbol != r["symbol"]:
            continue
        lines = r["body"].splitlines()
        if len(lines) > r["end"] - r["start"] + 1:
            lines = lines[1:]
        excerpt = "\n".join(lines[lo - r["start"] : hi - r["start"] + 1])
        if path.lower() in {"readme.md", "readme.rst", "readme.txt", "readme"}:
            return bool(excerpt.strip())
        if re.search(
            r"(?<!\w)" + re.escape(claim.symbol.split(".")[-1]) + r"(?!\w)", excerpt
        ):
            return True
    return False
