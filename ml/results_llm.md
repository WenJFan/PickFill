# PickFill + a local language model (Ollama)

New-wording test set: 1650 field-filling tasks from 150 scenarios. Ranker: the learned model in pickfill/ranker_model.json.

| Model | Field types right | Top-1: ranker alone | + model decides field type | + model chooses when unsure | Unsure cases asked | Fixed / broken | Time per type question | Time per choice |
|---|---|---|---|---|---|---|---|---|
| llama3.1 | 100% | 90.7% | 96.7% | **96.0%** | 89 | 20 / 32 | 2142 ms | 2182 ms |

## Field types the models gave

| Label | Expected | llama3.1 |
|---|---|---|
| Address line 1 | street | street |
| Amount to pay | amount | amount |
| Balance | amount | amount |
| Best number to reach you | tel | tel |
| Bill number | id | id |
| E-mail | email | email |
| Homepage | url | url |
| Invoice ID | id | id |
| Legal company name | org | org |
| Mailing address | street | street |
| Mobile | tel | tel |
| Organization | org | org |
| PO # | id | id |
| Payment deadline | date | date |
| Point of contact | name | name |
| Purchase order # | id | id |
| Telephone | tel | tel |
| URL | url | url |
| Work email | email | email |
| Your name | name | name |
| Zip/Postal | zip | zip |
| 公司名称 | org | org |
| 地址 | street | street |
| 截止日期 | date | date |
| 网址 | url | url |
| 联系人 | name | name |
| 联系电话 | tel | tel |
| 邮箱 | email | email |
| 邮编 | zip | zip |
| 金额 | amount | amount |
