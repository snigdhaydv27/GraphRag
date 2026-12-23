## obfuscated_eval · 40 questions · CPU · 4000 tokens

Stage | Recall | MRR | Verified citation precision | Abstention F1 | p95 ms
---|---:|---:|---:|---:|---:
Fixed dense | 0.688 | 0.615 | — | — | 11
AST dense | 0.578 | 0.814 | — | — | 9
Hybrid | 0.516 | 1.000 | — | — | 10
Graph | 0.781 | 0.786 | — | — | 16
Reranked | 0.781 | 1.000 | — | — | 619
Corrective | 0.969 | 0.828 | 0.942 | 0.762 | 9790

Stage six used `gemini-3.5-flash-lite`. The verifier accepted 65 of 69 proposed citations. The system returned cited answers for 27 of 32 in-scope questions and abstained on 8 of 8 out-of-scope questions.
