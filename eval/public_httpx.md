## public_httpx · 60 questions · CPU · 4000 tokens

Stage | Recall | MRR | Verified citation precision | Abstention F1 | p95 ms
---|---:|---:|---:|---:|---:
Fixed dense | 0.467 | 0.311 | — | — | 60
AST dense | 0.744 | 0.524 | — | — | 28
Hybrid | 0.700 | 0.463 | — | — | 141
Graph | 0.689 | 0.427 | — | — | 360
Reranked | 0.689 | 0.480 | — | — | 8480
Corrective | 0.711 | 0.490 | 0.854 | 0.698 | 5821

Stage six used `gemini-3.5-flash-lite`. The verifier accepted 41 of 48 proposed citations. The system returned cited answers for 32 of 45 in-scope questions and abstained on 15 of 15 out-of-scope questions.
