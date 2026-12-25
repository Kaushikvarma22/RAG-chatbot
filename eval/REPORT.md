# Accuracy report

Date: 25 December 2026. Model: `qwen3:4b-instruct`. Embeddings: `BAAI/bge-small-en-v1.5`.

| Measure | Result |
|---|---|
| Correct answers to answerable questions | 43/43 |
| Correct document cited | 43/43 |
| Unanswerable questions correctly refused | 9/10 |
| Average time per question | 3.8 s |

This is a small test on 3 short, made-up documents and one research paper
("Attention Is All You Need"), 53 questions in total. An answer counts as
correct when it contains the expected fact, so it is a basic check, not a full quality review.
Real documents, especially long or scanned ones, will likely score lower.

## Missed questions

- **What is the weight of one solar panel?** answered: The weight of one solar panel is not mentioned in the excerpts. states the power rating (400 watts) but does not provide the weight. No related information found in your documents.
