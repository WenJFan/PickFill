# Distillation: a small label classifier taught by llama3.1

The teacher (llama3.1 8B through Ollama) wrote 1473 labels for 13 kinds of value in 8 settings (6 English, 2 Chinese); it classified a random 200 of them back to the same kind 94% of the time. Labels written for several kinds were dropped (25), as were any that matched a validation or test label (24). The student is a logistic regression over words and 3-4 character pieces, trained on 1456 labels; C=1 and confidence threshold 0.3 chosen on the validation scenarios (below the threshold the rules' answer is kept). Size: 725 KB.

| | Field types right (30 unseen test labels) | Top-1, new-wording test (4400 tasks) | Top-1, demo scenario | Extra cost for the user |
|---|---|---|---|---|
| Rules decide the field type | 93% | 90.7% | 100% | none |
| Distilled classifier decides | 87% | **84.8%** | 100% | none (a small file, < 1 ms) |
| llama3.1 decides at run time (from ml/eval_llm.py) | 100% | 96.7% | – | ~5 GB model, ~2.2 s per field |

## Test labels

| Label | Expected | Rules | Distilled (confidence) |
|---|---|---|---|
| address line 1 | street | street | street (0.76) |
| amount to pay | amount | amount | amount (1.00) |
| balance | amount | amount | amount (0.88) |
| best number to reach you | tel | id | tel (0.89) |
| bill number | id | id | tel (0.72) |
| e-mail | email | email | email (0.81) |
| homepage | url | url | amount (0.41) |
| invoice id | id | id | id (0.97) |
| legal company name | org | org | org (0.99) |
| mailing address | street | street | street (0.96) |
| mobile | tel | tel | tel (0.88) |
| organization | org | org | org (0.95) |
| payment deadline | date | amount | amount (0.44) |
| po # | id | id | id (0.85) |
| point of contact | name | name | amount (0.33) |
| purchase order # | id | id | id (0.99) |
| telephone | tel | tel | tel (0.92) |
| url | url | url | url (0.69) |
| work email | email | email | email (0.98) |
| your name | name | name | name (0.93) |
| zip/postal | zip | zip | zip (1.00) |
| 公司名称 | org | org | org (0.98) |
| 地址 | street | street | street (0.35) |
| 截止日期 | date | date | date (0.95) |
| 网址 | url | url | url (0.81) |
| 联系人 | name | name | → rules (0.25) |
| 联系电话 | tel | tel | tel (0.90) |
| 邮箱 | email | email | email (0.60) |
| 邮编 | zip | zip | zip (0.55) |
| 金额 | amount | amount | amount (0.97) |

## How much the result depends on the confidence threshold (top-1, new-wording test, same classifier)

| Threshold (below it, the rules decide) | 0.3 | 0.4 | 0.5 | 0.6 | 0.7 | 0.8 |
|---|---|---|---|---|---|---|
| Top-1 | 84.8% | 87.7% | 90.7% | 90.7% | 90.7% | 92.7% |

The validation scenarios could not choose a threshold (every setting scored 99.3% there), and the test result swings from
-6 to +2 points with it, so the distilled classifier is not reliable enough to ship as is. The cause is coverage: the
teacher's 1,456 labels never contain words such as "deadline" or "reach you", so the student cannot learn them, while
llama3.1 itself gets every test label right (+6 points). Next steps: ask the teacher for word-level knowledge (keywords
per kind of value, which generalize better than whole labels), or use a small pretrained embedding model.

## Second try: distilling keywords instead of whole labels

The teacher listed keywords for each kind of value (78 requests: 13 kinds × English/Chinese × 3 rounds; 1,538 distinct
words). The prompt's examples avoided every word of the test labels. A label's type was taken from the last keyword in it
(longest match), otherwise from the rules; no threshold to tune.

| Keyword list | Words | Field types right (30 test labels) | Top-1, new-wording test |
|---|---|---|---|
| Rules only (for comparison) | – | 93% | 90.7% |
| Every keyword the teacher gave (one mention is enough) | 1,308 | 90% | 87.3% |
| Keywords the teacher gave at least twice | 350 | 90% | 87.3% |

Still not better. The teacher never offered "deadline", gave "reach" only once, and listed noisy words ("地址" under
state, "bill" under amount), so the keyword list misses exactly the hard labels and adds a few new mistakes.

## Conclusion

Both ways of distilling llama3.1 into a small file fell short of the rules it was meant to improve on, because the
knowledge that helps (what "deadline" or "reach you" ask for) did not come out in what the teacher generated, even
though the teacher uses it when asked directly (100% of test labels right). PickFill therefore ships the learned ranker
(90.7%) and, for people who already run Ollama, asks the local model for the field type in the background
(96.7%, about 2 s the first time a label is seen, cached afterwards).
