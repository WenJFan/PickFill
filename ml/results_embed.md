# A small pretrained embedding model (model2vec potion-base-8M)

The model (30 MB download, 7.5 MB after int8 conversion, pure-Python tokenizer and lookup, no extra libraries) gives each
field label and each value's surrounding words a meaning vector. It was tried in two ways.

| Setting | Top-1, new-wording test | Top-3 |
|---|---|---|
| Learned ranker, no embeddings (shipped) | **90.7%** | 98.3% |
| + embedding features (label ↔ kind of value, label ↔ words around the value) | 89.8% | 99.1% |
| + embedding features, and the teacher's 1,349 labels added as training labels | 89.6% | 95.5% |

Typing the 30 test labels by the closest kind of value (nearest centroid of training labels) gets 23 right (77%), against
93% for the rules: it fixes "Best number to reach you" (phone, 0.52 vs 0.31) but calls "Payment deadline" an amount
(0.48 vs 0.43 for date), calls "Mailing address" an email, and knows no Chinese words (the model is English-only).

So the embedding model is not shipped. The one approach that clearly helps with unfamiliar labels is asking a local
language model at run time (96.7%), which PickFill does in the background when Ollama is running. Code kept for the
record: pickfill/embed.py, ml/build_embed.py, `python ml/train.py --embed --teacher`.
