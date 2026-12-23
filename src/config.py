import os
from pathlib import Path

from dotenv import load_dotenv

load_dotenv()
DATA = Path(os.getenv("INDEX_DIR", ".data/index"))
MODEL = os.getenv("EMBED_MODEL", "Xenova/bge-small-en-v1.5")
RANK = os.getenv("RERANK_MODEL", "Xenova/bge-reranker-base")
LIMIT = int(os.getenv("CHUNK_TOKENS", "420"))
if not 128 <= LIMIT <= 450:
    raise ValueError("Choose CHUNK_TOKENS between 128 and 450")
BUDGET = int(os.getenv("TOKEN_BUDGET", "4000"))
CAP = int(os.getenv("HUB_CAP", "25"))
POOL = int(os.getenv("GRAPH_POOL", "20"))
HOPS = int(os.getenv("GRAPH_HOPS", "2"))
SIZE = int(os.getenv("MAX_REPO_MB", "50")) * 1024**2
if HOPS not in (1, 2) or min(BUDGET, CAP, POOL, SIZE) < 1:
    raise ValueError(
        "Use 1 or 2 graph hops and positive budget, degree, pool and size limits"
    )
