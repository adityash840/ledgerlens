# LedgerLens eval - 2026-12-17T12:06:42+00:00

Model `google_genai:gemini-3.5-flash-lite` · prompts `sql-v5/answer-v2` · dialect `sqlite` · embeddings `BAAI/bge-small-en-v1.5`

## Schema retrieval (30 questions, 14 tables)

| Retriever | Recall@3 | Recall@4 | Recall@6 | MRR | Agent context: all tables found | Tables sent | Schema tokens saved |
|---|---|---|---|---|---|---|---|
| bm25 | 94.2% | 98.5% | 98.5% | 0.967 | 100.0% | 7.77 | 39% |
| vector | 92.0% | 98.5% | 98.5% | 0.961 | 100.0% | 7.8 | 40% |
| hybrid | 93.9% | 98.5% | 99.3% | 0.983 | 100.0% | 7.93 | 38% |

## End-to-end

- **Execution accuracy: 96.7%** (29/30)
- Guardrail pass rate: 100.0%
- Valid SQL rate: 100.0% · first-try: 100.0% · fixed by self-repair: 0
- Latency p50 12.0s · p95 14.8s
- Tokens in/out: 74,277 / 11,696 · cost $0.0000 ($0.00000/question)

| Difficulty | Accuracy | n |
|---|---|---|
| easy | 100.0% | 8 |
| hard | 90.0% | 10 |
| medium | 100.0% | 12 |

### Failures

**h07** How many customers ordered in 2024 but placed no orders at all in 2025?  
_no column matches expected column 1 (sample [78.0])_
```sql
SELECT
  COUNT(*) AS customer_count
FROM (
  SELECT DISTINCT
    customer_id
  FROM sales_orders
  WHERE
    order_date BETWEEN '2024-01-01' AND '2024-12-31' AND status <> 'cancelled'
  EXCEPT
  SELECT DISTINCT
    customer_id
  FROM sales_orders
  WHERE
    order_date BETWEEN '2025-01-01' AND '2025-12-31' AND status <> 'cancelled'
)
LIMIT 500
```

