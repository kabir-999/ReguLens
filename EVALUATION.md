# Retrieval evaluation

This file reports how well ReguLens finds the right regulatory documents for a question, and what
that costs in latency. The numbers come from one real run, recorded in
`evaluations/eval_results_sebi_v1.json`. They are **not** a statement about answer quality,
legal correctness or performance on other corpora. Read the limitations before quoting them.

## What was measured

| Item | Value |
|---|---|
| Corpus | 24 public SEBI circulars dated 27 Oct to 23 Dec 2026, 764 current chunks. Fetched from sebi.gov.in by ReguLens's own connector (RSS feed plus the public Circulars listing), honouring robots.txt |
| Dataset | `backend/benchmarks/sebi_circulars_v1.json`: 43 queries. 24 paraphrased navigational queries, 13 factual questions answered by a specific passage, 6 multi-document topic queries |
| Labels | Document-level graded relevance: 2 = primary, 1 = related. Documents not listed for a query count as non-relevant |
| Unit of ranking | Documents. Chunk hits are mapped to their document and de-duplicated, and each document keeps its best rank |
| Metrics | Recall@K, Precision@K, MRR, nDCG@K (gain 2^rel − 1, log2 discount), with K ∈ {1, 3, 5, 10}. Latency per query, p50 and p95 over 3 repeats |
| Models | BAAI/bge-m3 embeddings, BAAI/bge-reranker-base cross-encoder, both run locally on CPU |
| Hardware | Apple silicon laptop (arm64, macOS), single process, models warm |

The four configurations isolate each retrieval stage:

* **bm25**: lexical only.
* **dense**: BGE-M3 vectors in Qdrant only.
* **hybrid**: BM25 and dense, fused with Reciprocal Rank Fusion (k = 60).
* **hybrid_rerank**: hybrid plus cross-encoder reranking of the top 24 candidates. This is the production ranking; graph expansion is off because it adds context without reordering.

## Results

| Config | MRR | R@1 | nDCG@1 | R@3 | nDCG@3 | R@5 | nDCG@5 | R@10 | nDCG@10 | p50 ms | p95 ms |
|---|---|---|---|---|---|---|---|---|---|---|---|
| bm25 | 0.926 | 0.764 | 0.845 | 0.985 | 0.930 | 0.985 | 0.930 | 0.992 | 0.935 | 1 | 1 |
| dense | 0.988 | 0.864 | 0.977 | 0.992 | 0.986 | 1.000 | 0.988 | 1.000 | 0.988 | 49 | 56 |
| hybrid | 0.973 | 0.841 | 0.954 | 0.992 | 0.972 | 1.000 | 0.978 | 1.000 | 0.978 | 48 | 52 |
| hybrid_rerank | **0.988** | **0.864** | **0.977** | **1.000** | **0.990** | **1.000** | **0.990** | **1.000** | **0.990** | 1047 | 1930 |

Precision@K equals (number of relevant documents in the top K) / K. Most queries have only one
relevant document, so its ceiling falls with K. Precision@1 was 0.861, 0.977, 0.954 and 0.977 for
the four configurations, and Precision@5 was 0.242 to 0.251. The full per-K values are in the JSON
file.

MRR by query type:

| Config | Paraphrase (24) | Factual (13) | Multi-document (6) |
|---|---|---|---|
| bm25 | 0.910 | 0.962 | 0.917 |
| dense | 0.979 | 1.000 | 1.000 |
| hybrid | 0.951 | 1.000 | 1.000 |
| hybrid_rerank | 0.979 | 1.000 | 1.000 |

Queries whose first relevant document was not ranked first:

* bm25: p10, p12, p18, p23, f03 and m01, at ranks 2–3.
* dense: p10, at rank 2.
* hybrid: p10 at rank 3 and p12 at rank 2.
* hybrid_rerank: p10, at rank 2.

p10 ("IT and cyber security rules applying to subsidiaries of stock exchanges and depositories") is
consistently confused with the business-continuity circular for the same institutions, which uses
much of the same vocabulary.

## What the results do and don't show

* **Dense retrieval carries most of the quality on this corpus.** BM25 alone misses paraphrased
  queries. That is expected: those queries deliberately avoid the circular titles' wording.
* **RRF fusion costs a little here.** Hybrid ranks below dense alone (MRR 0.973 vs 0.988),
  because BM25's mistakes pull some rankings down. The reranker recovers this and gets the best
  score on every cut-off, but its MRR only ties dense alone.
* **The reranker is the main latency cost.** It takes p50 ≈ 1.0 s and p95 ≈ 1.9 s on CPU for 24
  candidates, against about 50 ms for retrieval without it. Running it on a GPU, or lowering
  `RETRIEVAL_RERANK_K`, are the obvious levers. On a corpus this small its quality gain does not
  justify the cost; that conclusion needs re-testing on a larger corpus before changing defaults.
* **The scores sit near the ceiling.** With 24 documents, most of them on distinct topics, finding
  the right one is easy. These numbers will not carry over to a corpus of thousands of RBI and SEBI
  documents with many near-duplicates (master directions and their amendments). Treat them as a
  regression baseline, not as expected production accuracy.

## Limitations (read before citing)

1. **Who wrote the queries and labels.** The AI build assistant wrote them after reading the
   ingested text. Compliance professionals did not review them, so the queries may echo the
   documents' wording more closely than real users would.
2. **Small and single-regulator.** The dataset has 43 queries over 24 documents, all from SEBI. RBI
   documents could not be fetched automatically: rbidocs.rbi.org.in serves a JavaScript bot
   challenge, and ReguLens does not bypass it. IRDAI's robots.txt disallows automated access.
   Neither regulator is represented.
3. **Document-level relevance only.** No clause-level or passage-level judgements exist, so this
   does not measure whether the cited clause is the right one. The Verification Agent's checks on
   quotes and figures are covered by unit tests, not by this benchmark.
4. **Answer quality not measured.** No LLM was configured during this run, so the assistant ran in
   extractive mode. Faithfulness and answer correctness of generated text have not been evaluated.
5. **Latency was measured in-process on one laptop.** It excludes HTTP, nginx and concurrency.

## Reproducing

From `backend/`, against a database where the corpus has been ingested:

```bash
python -m app.evaluation.run --dataset benchmarks/sebi_circulars_v1.json --repeats 3 \
    --out ../evaluations/eval_results_sebi_v1.json
```

Queries whose labelled documents are missing from the database are reported as skipped, not
scored. Labels reference documents by their official source URL, so the dataset works on any
database that ingested the same circulars. To grow the benchmark, add documents (with
`source_url`) and queries to the JSON file. Ideally, have a compliance professional write or
review the new queries.

The metric functions are in `app/evaluation/metrics.py` and are unit-tested in
`tests/test_evaluation_metrics.py`.
