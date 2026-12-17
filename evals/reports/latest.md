# LedgerLens eval - 2026-12-17T07:56:10+00:00

Model `google_genai:gemini-3.8-flash` · prompts `sql-v5/answer-v2` · dialect `sqlite` · embeddings `BAAI/bge-small-en-v1.5`

## Schema retrieval (30 questions, 14 tables)

| Retriever | Recall@3 | Recall@4 | Recall@6 | MRR | Agent context: all tables found | Tables sent | Schema tokens saved |
|---|---|---|---|---|---|---|---|
| bm25 | 94.2% | 98.5% | 98.5% | 0.967 | 100.0% | 7.77 | 39% |
| vector | 92.0% | 98.5% | 98.5% | 0.961 | 100.0% | 7.8 | 40% |
| hybrid | 93.9% | 98.5% | 99.3% | 0.983 | 100.0% | 7.93 | 38% |

