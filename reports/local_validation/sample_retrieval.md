### Chunk-level (queries evaluated: 8)

| System | nDCG@10 | Recall@20 | MRR | MAP | p vs baseline |
|---|---|---|---|---|---|
| tfidf | 0.924 | 0.938 | 0.938 | 0.838 | 1.000 |
| bm25 | 0.924 | 0.938 | 0.938 | 0.838 |  |
| dense | 0.992 | 1.000 | 1.000 | 0.963 | 0.101 |
| hybrid | 0.986 | 1.000 | 1.000 | 0.938 | 0.023 |

### no_answer queries (queries evaluated: 0, reported separately, not in averages)

| System | Any grade>=1 in top 10 | Grade 2 in top 10 | Mean top-1 score (no_answer) | Mean top-1 score (answerable) |
|---|---|---|---|---|
| tfidf | 0.000 | 0.000 | 0.000 | 0.551 |
| bm25 | 0.000 | 0.000 | 0.000 | 5.776 |
| dense | 0.000 | 0.000 | 0.000 | 0.761 |
| hybrid | 0.000 | 0.000 | 0.000 | 0.033 |

### Corpus gaps (count: 0, answerable but no doc graded >= 1, not in averages)

none
