# GraphRag · Tracegraph

Explore a Python repository by question or qualified name. Each result includes its source span, how it was retrieved, and clickable dependency links labeled **Static** or **Heuristic**. Search runs on a CPU without an account. Optional Gemini generation adds a corrective evidence check and citation filtering.

## Analyze a public Python repository

Open [Tracegraph](https://tracegraph-pi.vercel.app), paste a public repository URL such as `https://github.com/pallets/markupsafe`, and choose **Analyze repo**. Keep the tab open while indexing. Ask a question like “How does escape handle HTML characters?” Select **Ask Gemini** for a generated answer. This sends the question and retrieved excerpts to Gemini. Use the repository menu to switch indexes and **Close repo** to release a slot.

The server reads the default branch from GitHub without checking out files or executing repository code. Imports include eligible Python files and a bounded README introduction. Free hosting limits each archive to 8 MiB, 250 Python files, 1 MiB of Python in total, 256 KiB per file, 8 KiB per line and 2,500 chunks. Parsing times out after 90 seconds. One import runs at a time with four active temporary indexes across all visitors. Large or complex projects may need the local CLI.

### Repeat imports

Tracegraph downloads the current public GitHub archive on each import. The server keeps up to four parsed snapshots for reuse within 24 hours. An identical archive skips parsing. When files change, Tracegraph parses the new snapshot and computes embeddings only for new or changed chunks. It also reuses duplicate chunks during the first import. Each session gets its own SQLite database and embedded Qdrant collection.

In one Render Free test of [GraphRag at `80dcd00`](https://github.com/snigdhaydv27/GraphRag/tree/80dcd00), the first import took **117.43 seconds** and reused 59 duplicate embeddings. After closing the session, importing the same commit took **5.65 seconds** and reused all **297 embeddings**. That repeat import was about **21× faster** with the server cache available. Both timings include polling until the index was ready. Results vary with repository size, server load and cache availability.

Sessions expire after 30 idle minutes or a server restart. If a search encounters an expired session, the explorer tries to restore the selected repository and retry the question once. The browser can keep up to four signed bundles of chunk fingerprints and embeddings in Cache Storage. They exclude questions, answers and session keys. A server restart clears the parsed snapshots, but a valid browser bundle can still save embedding work after parsing. Clear site data to remove local bundles. If neither cache is usable, Tracegraph builds a fresh index.

## Local demo

For a new clone, follow [Fresh setup](#fresh-setup) first. If you already have the models and an HTTPX index, start a single server.

```powershell
.venv\Scripts\python -m uvicorn src.api:app --workers 1
```

Open [the explorer](http://127.0.0.1:8000/) or [the API docs](http://127.0.0.1:8000/docs). Search for `BaseClient._build_redirect_request`, select the method, then follow the edge to `_redirect_headers`. Try “How are authorization headers handled on redirects?” with and without reranking. Suggestions come from the active index.

## Fresh setup

Use Python 3.12 or 3.13 with SQLite FTS5 and Git. Development and measurements used Windows and Python 3.13.1. The first setup downloads two quantized ONNX models and tokenizers, about 330 MB. Model files, repository data, credentials and caches stay out of Git.

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
.venv\Scripts\python -m src.models
git clone --depth 1 --branch 0.28.1 https://github.com/encode/httpx .data/httpx
.venv\Scripts\python -m src.ingest --path .data/httpx
.venv\Scripts\python -m uvicorn src.api:app --workers 1
```

On POSIX systems use `.venv/bin/python`. Run commands from the project root. Stop the server before reindexing because embedded Qdrant takes an exclusive lock. Each index directory holds one repository. Set `INDEX_DIR` to switch between snapshots. Run one of the following in the activated environment.

```sh
python -m src.ingest --path /path/to/repository
python -m src.ingest --path /path/to/repository --committed
python -m src.ingest --repo-url https://github.com/encode/httpx
```

The first command includes working tree edits. The second reads committed blobs, uses Git diff when the prior commit is available, and ignores uncommitted changes. The third makes a fresh shallow clone without checkout and compares file hashes. Repeated runs reparse changed files, rebuild graph links from persisted references and update affected vectors. Interrupted vector writes resume from SQLite's dirty flags and deletion queue. The `--lexical` option skips vector sync. Tokenizer files are still required.

## How it works

```mermaid
flowchart LR
  A[Local files or Git blobs] --> B[Filter and redact]
  B --> C[Tree-sitter and Python AST]
  C --> D[SQLite chunks, FTS5 and edges]
  C --> E[BGE embeddings in Qdrant]
  D --> F[Exact names and weighted rank fusion]
  E --> F
  F --> G[Bounded graph expansion]
  G --> H[Optional BGE reranking]
  H --> I[Evidence browser]
  H --> J[Optional Gemini set grader]
  J -->|One rewrite| F
  J --> K[Verify each citation or abstain]
```

- [Ingestion](src/ingest.py) accepts local directories and exact HTTPS GitHub repository URLs. Git hooks, credential prompts and HTTP redirects are disabled. Local traversal excludes symlinks and junctions. The default 50 MiB limit covers selected working-tree files or regular Git blobs. The initial Git transfer can exceed this limit. Run ingestion only as a trusted operator.
- [Parsing](src/parser.py) uses Tree-sitter statement boundaries and Python AST scopes. Class headers and method signatures form separate source spans so a citation cannot silently span omitted bodies. Methods carry a class context comment. Small symbols can be shorter than 128 tokens. Long lines split when necessary. YAML and pyproject metadata use line chunks. Invalid Python falls back to text without resolved references.
- [Indexing](src/graph.py) stores directed calls, imports, inheritance and decorators. Imports can resolve through re-exports. Unresolved names can produce up to three heuristic candidates. Dynamic dispatch, shadowing, runtime patches and nested definitions limit static accuracy.
- [Retrieval](src/retriever.py) combines exact names, FTS5 and normalized BGE vectors using weighted reciprocal rank fusion. Five seeds expand up to two hops, with a default incoming degree limit of 25 and a final pool of 20. Both tokenizers count each chunk. The default chunk cap is 420, the maximum is 450, and questions are limited to 56 tokens. Inference rejects oversized inputs.
- [Generation](src/crag.py) requests a structured grade and claims together. One rewrite allows one additional retrieval and grading pass. Redacted code is escaped inside untrusted delimiters. A SQLite cache keys responses by model, instructions and evidence prompt. [Verification](src/verifier.py) checks the indexed snapshot, path, line bounds, retrieved span and symbol identity. Code citations must include the short symbol name. README citations must reference nonempty text. Invalid claims are dropped. This checks provenance only. It cannot prove the claim follows from the code.
- [FastAPI](src/api.py) serves the [frontend](frontend/) and repository API. Send `{"url":"https://github.com/owner/repository"}` to `POST /api/import`. Keep the returned session key private and send it as `X-Session` to poll `GET /api/index`, search with `POST /api/search` or release the session with `POST /api/close`. The index response reports snapshot reuse in `cached` and the number of reused embeddings in `reused`. The browser downloads signed vectors from `GET /api/embeddings` and sends them as a binary body to `POST /api/restore?url=...`. Searches accept `question`, `rerank` and `generate` and default to ten requests per minute per client IP.

## Benchmark results

CPU, four ONNX threads, local Qdrant, 4,000 retrieved tokens maximum. HTTPX 0.28.1 contributed 17,944 indexed lines across 62 files, including tests and metadata. The index contains 2,653 chunks and 2,963 edges, of which 676 resolved statically. The rest are explicitly labeled heuristic.

| Retrieval stage | HTTPX recall | MRR | p95 ms | Synthetic recall | MRR | p95 ms |
|---|---:|---:|---:|---:|---:|---:|
| Fixed 500-character dense | .467 | .311 | 60 | .688 | .615 | 11 |
| AST dense | **.744** | **.524** | 28 | .578 | .814 | 9 |
| Hybrid | .700 | .463 | 141 | .516 | **1.000** | 10 |
| Graph | .689 | .427 | 360 | .781 | .786 | 16 |
| Reranked | .689 | .480 | 8,480 | .781 | **1.000** | 619 |
| Corrective | .711 | .490 | 5,821 | **.969** | .828 | 9,790 |

AST dense performed best on HTTPX. Graph expansion helped the synthetic service, where opaque names obscure cross-file dependencies. Reranking improved first-hit rank over the graph stage at substantial CPU cost. The explorer defaults to graph retrieval and leaves reranking optional.

### Live Gemini evaluation

All 100 questions used Gemini 3.5 Flash-Lite on a free-tier project with billing disabled. The run produced 121 fresh grades, including 21 reformulations. Of those reformulations, 17 produced at least one verified citation. The initial availability tests with Gemini 3.8 Flash failed under load and are excluded from the scores.

| Suite | Accepted citations | In-scope answers | Out-of-scope abstentions | Abstention F1 |
|---|---:|---:|---:|---:|
| HTTPX | 41/48 (85.4%) | 32/45 | 15/15 | 0.698 |
| Synthetic | 65/69 (94.2%) | 27/32 | 8/8 | 0.762 |
| Pooled | 106/117 (90.6%) | 59/77 | 23/23 | 0.719 |

The system abstained on 18 answerable questions. A verified citation shows that the symbol and lines exist in retrieved evidence. Answer correctness was not independently graded. Stage-six recall and MRR use the final evidence pack even when the answer is withheld.

Two synthetic requests hit temporary rate limits. Both succeeded after waiting 65 seconds each. The slowest synthetic question took 71.7 seconds. The stages ran at different times under varying CPU load, so the lower HTTPX p95 for stage six does not establish a speed improvement.

The [HTTPX report](eval/public_httpx.md) covers 45 answerable and 15 out-of-scope questions. The [synthetic report](eval/obfuscated_eval.md) covers 32 answerable and eight out-of-scope questions across a generated 32-file service. Synthetic questions follow two templates, so the scores do not establish generalization. Both suites were used during development. Latencies include model work and local search, exclude indexing and the FastAPI layer, and may reflect competing CPU activity. Stage six includes remote API time and retry delays.

Recall is the mean fraction of labeled path and line targets present in the evidence for answerable queries. MRR uses the first matching chunk. A partial line counts as a line hit. The budget sums per-chunk token counts and excludes prompt framing. All queries contribute to p95. Stage six measures the fraction of generated citations accepted before filtering and the F1 of abstaining on out-of-scope questions. An answer with no valid citations counts as an abstention. The verifier measures source attribution, not factual accuracy.

### Reproduce

```sh
git clone --depth 1 --branch 0.28.1 https://github.com/encode/httpx .data/httpx
python -m src.ingest --path .data/httpx
python -m eval.run_eval --suite eval/public_httpx.jsonl --budget-tokens 4000
python -m eval.run_eval --suite eval/obfuscated_eval.jsonl --budget-tokens 4000
python -m pytest -q
ruff check .
ruff format --check .
node --check frontend/app.js
node --test tests/session.test.cjs
```

Skip cloning if the pinned checkout already exists. The first five stages use local models and separate evaluation indexes. Use `--limit 2` to sample two examples from each class. `python -m eval.build` regenerates labels and the synthetic fixture from a fixed seed. Keep source versions and model files constant when comparing runs. Tie order, quantization, line endings and CPU load can affect results.

## Configuration and privacy

Copy [.env.example](.env.example) to `.env` for overrides. Disk-backed Qdrant is the default. For a separate Qdrant server set `QDRANT_URL` and use a distinct `QDRANT_COLLECTION` prefix per installation. Reindex into a fresh directory when switching storage or model weights. Default model downloads are checked against [file digests](src/model_checksums.json).

Generation stays disabled unless both `GEMINI_API_KEY` and `GEMINI_MODEL` are set on the backend. Use only a model available under your free quota with billing disabled. The **Ask Gemini** control and stage six send the question and retrieved excerpts to the provider. Each question can require two grades. Temporary errors can trigger additional attempts. No paid fallback is configured. Cache hits affect end-to-end timing.

After running both offline suites, use these commands to append stage six and independently check the resulting reports. Alternatively, run each suite once with `--stages 6`. The live benchmark uses `gemini-3.5-flash-lite` with low thinking. The default request timeout is 120 seconds. Override these settings with `GEMINI_MODEL`, `GEMINI_THINKING_LEVEL` and `GEMINI_TIMEOUT_MS`.

```sh
python -m eval.run_eval --suite eval/public_httpx.jsonl --corrective-only
python -m eval.run_eval --suite eval/obfuscated_eval.jsonl --corrective-only
python -m eval.audit
```

The evaluator stores per-question traces under `.data/bench/index` and `.data/opaque-ast`. Keep these local. If the project hits a daily quota, wait for it to reset and rerun the affected suite with `--corrective-only`. Cached grades are reused when the model, thinking level, prompt and evidence match. Repeating a run rewrites the local timing trace. Provider failures stop the run without scoring unfinished questions.

Regex and entropy filters can miss secrets or redact benign text. Only use public or approved code for external generation. The local API exposes indexed excerpts without authentication. Keep private indexes on loopback. Never publish `.data`, `.env` or a private snapshot. Do not execute code from indexed repositories.

## Hosted demo configuration

The Vercel Hobby frontend uses a single Render Free Python worker. The default hosted demo builds an embedded Qdrant index alongside SQLite. It needs no Qdrant account, API key or persistent disk. Each deployment rebuilds the pinned dataset. Runtime changes are ephemeral. Leave automatic deploys off to conserve build minutes.

The app serves excerpts of public HTTPX source under [its license](frontend/httpx-license.txt). Leave `HOSTED_DEMO`, `QDRANT_URL` and `QDRANT_API_KEY` unset. The embedded demo flag enables vector sync even on older Render build commands that pass `--lexical`.

Set these nonsecret Render variables for the smaller CPU configuration. It uses a quantized MiniLM cross-encoder and a smaller candidate pool. The benchmark above uses the original local BGE reranker.

```dotenv
EMBEDDED_DEMO=1
OPENBLAS_NUM_THREADS=1
INDEX_DIR=.data/hosted/demo
RERANK_MODEL=Xenova/ms-marco-MiniLM-L-6-v2
CPU_THREADS=1
ONNX_BATCH_SIZE=2
LOW_MEMORY=1
GRAPH_POOL=10
TOKENIZERS_PARALLELISM=false
QDRANT_COLLECTION=tracegraph
GEMINI_MODEL=gemini-3.5-flash-lite
```

Set `INDEX_CACHE_KEY` on Render to a stable, randomly generated secret so the server can verify saved embeddings across restarts. Without it, the signing key lasts for one process. Set `GEMINI_API_KEY` for generation and `FRONTEND_ORIGIN` to the Vercel production origin. Keep both secrets out of Git and Vercel.

Run the following build from the repository root.

```sh
set -e
pip install -r requirements.txt
python -m src.models
demo=$(mktemp -d)
git -c core.hooksPath=/dev/null clone --no-checkout --depth 1 --branch 0.28.1 https://github.com/encode/httpx "$demo/httpx"
test "$(git -C "$demo/httpx" rev-parse HEAD)" = "26d48e0634e6ee9cdc0533996db289ce4b430177"
python -m src.ingest --path "$demo/httpx" --committed
```

- Start with `uvicorn src.api:app --host 0.0.0.0 --port $PORT --workers 1`. Use `/healthz` for liveness. Verify `/api/index` reports local storage and `dense=true`. Search results should include `Dense` in the evidence sources.
- Set the Vercel root to `frontend` and configure `API_ORIGIN` as the HTTPS Render origin. The build writes only public assets into `dist`. The initial search may take longer after the server has been idle.
