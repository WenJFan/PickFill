# PickFill ranker: rules vs. learned model

Trained on 13200 synthetic field-filling tasks (1200 scenarios); logistic regression, C=3.0, word-feature scale 1.0, 11256 weights. C and the scale were chosen on a separate validation set with its own wording.

Top-1 = the number-1 suggestion is the correct value. Top-3 = the correct value is among 1, 2, 3.

| Test set | Tasks | Rules top-1 | Rules top-3 | ML (rule features only) top-1 | ML (full) top-1 | ML (full) top-3 |
|---|---|---|---|---|---|---|
| Test: new wording | 4400 | 80.2% | 93.0% | 83.1% | **90.7%** | 98.3% |
| Test: familiar wording | 4400 | 83.0% | 95.2% | 85.8% | **99.3%** | 99.7% |
| Demo scenario (hand-made) | 10 | 100.0% | 100.0% | 100.0% | **100.0%** | 100.0% |

Ceiling: the correct value was detected at all in 99.7% of the new-wording tasks.

## Where it still fails

Almost all remaining mistakes come from three test labels whose key words never appear in training labels:
"Best number to reach you" (0 of 46 right), "Payment deadline" (17 of 101) and "Bill number" (43 of 95; it is
ambiguous between the invoice and the PO number). The model has never seen "reach", "deadline" or "bill" in a
label, so it cannot tell what kind of value they ask for. Every other test label is 90-100% right. A pretrained
text-embedding model, which knows that "reach" is about phones and "deadline" about dates, is the next step.

## Top-1 by field type (new wording)

| Field type | Tasks | Rules | ML |
|---|---|---|---|
| amount | 596 | 60% | 71% |
| date | 204 | 100% | 100% |
| email | 400 | 63% | 98% |
| id | 895 | 52% | 78% |
| name | 400 | 100% | 100% |
| org | 400 | 96% | 100% |
| street | 400 | 99% | 100% |
| tel | 305 | 93% | 95% |
| url | 400 | 100% | 100% |
| zip | 400 | 96% | 98% |

## Largest learned weights

| Feature | Weight |
|---|---|
| `match` | +13.74 |
| `bias` | -12.86 |
| `b:street:bill` | -11.05 |
| `b:zip:bill` | -10.69 |
| `other` | -8.27 |
| `p:invoice|invoice` | +6.30 |
| `lt:date>amount` | -6.03 |
| `ty:org>org` | +5.54 |
| `p:order|po` | +4.64 |
| `p:purchase|po` | +4.64 |
| `ty:name>name` | +4.57 |
| `stale` | -4.13 |
| `p:invoice|po` | -4.13 |
| `lt:due>amount` | -3.68 |
| `w:invoice` | -3.67 |
| `p:invoice|order` | -3.65 |
| `hit_local` | +3.51 |
| `p:po|invoice` | -3.30 |
| `lt:payment>date` | +3.28 |
| `lt:payment>amount` | -3.27 |
| `ty:zip>zip` | +3.18 |
| `ty:amount>amount` | -3.11 |
| `p:order|invoice` | -3.00 |
| `p:purchase|invoice` | -3.00 |
| `lt:amount>date` | -2.99 |
| `dup` | -2.90 |
| `ty:street>street` | +2.89 |
| `ctx` | +2.85 |
| `p:invoice|purchase` | -2.81 |
| `lt:date>date` | +2.72 |

## When Enter is allowed to fill (new-wording test set, 3300 tasks)

PickFill fills on Enter only when the model is sure; otherwise the user presses 1, 2, 3 or clicks.

| Rule for "sure" | Sure on | Correct when sure | Silent mistakes (all tasks) |
|---|---|---|---|
| always (no gate) | 100% | 90.7% | 9.3% |
| top ≥ 0.80 and lead ≥ 0.50 | 93% | 94.0% | 5.6% |
| top ≥ 0.90 and lead ≥ 0.70 **(used)** | 90% | 95.4% | 4.2% |
| top ≥ 0.95 and lead ≥ 0.90 | 88% | 96.7% | 2.9% |
