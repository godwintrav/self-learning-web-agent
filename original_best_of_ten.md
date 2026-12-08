# December 6 Best-of-Ten Evidence

Ten separate learning CLI invocations used Avery's original frozen synthetic profile (`data/profile-archive/avery-frozen.json`) and the [Greenhouse Software Engineer form](https://job-boards.greenhouse.io/greenhouse/jobs/8214721). Each launched a fresh Chromium context. Browser writes were blocked, and neither learning nor replay pressed final Submit. MongoDB remained held out. The provider returned `gpt-5.4-mini-2026-03-17`.

## Ranked attempts

Verified success requires reaching the pre-submit stop, passing browser readback, and matching the independent 18-field answer key. The audit checks the saved locator and profile key against the hand-specified reference and checks the selected branch for boolean options. Each field executor invocation counts as one attempted form action, even when it fails. Discovery and verification reads are outside that count.

Ranking uses verified success first, fewer actions, known cost before unavailable cost, lower estimated cost, shorter elapsed time, then lower attempt number. Attempts without a saved workflow have no independent mapping audit.

| Rank | Attempt | Outcome | Audited answers | Actions | Calls | Input / output tokens | Estimated USD | Seconds | Workflow ID | Raw JSONL |
| ---: | ---: | --- | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- |
| 1 | 3 | Verified pre-submit | 18/18 | 18 | 1 | 1268 / 457 | $0.00300750 | 21.634 | `ec936b6e-7369-44a9-9694-042dfe48c9c1` | [ec936b6e-7369-44a9-9694-042dfe48c9c1.jsonl](logs/ec936b6e-7369-44a9-9694-042dfe48c9c1.jsonl) |
| 2 | 6 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 9.599 | `f4245971-59ff-47d9-ba5c-62ae7fb7c019` | [f4245971-59ff-47d9-ba5c-62ae7fb7c019.jsonl](logs/f4245971-59ff-47d9-ba5c-62ae7fb7c019.jsonl) |
| 3 | 7 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 10.257 | `92a556bc-ed6f-4b10-8b19-03bfb1e1271a` | [92a556bc-ed6f-4b10-8b19-03bfb1e1271a.jsonl](logs/92a556bc-ed6f-4b10-8b19-03bfb1e1271a.jsonl) |
| 4 | 5 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 11.206 | `2303956d-a938-40ff-a5b9-27b754c87856` | [2303956d-a938-40ff-a5b9-27b754c87856.jsonl](logs/2303956d-a938-40ff-a5b9-27b754c87856.jsonl) |
| 5 | 9 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 11.418 | `3581f8d9-80b4-421f-a353-87251b732768` | [3581f8d9-80b4-421f-a353-87251b732768.jsonl](logs/3581f8d9-80b4-421f-a353-87251b732768.jsonl) |
| 6 | 4 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 12.089 | `c7817e9c-ea15-43e9-8d10-1d81c3e5488b` | [c7817e9c-ea15-43e9-8d10-1d81c3e5488b.jsonl](logs/c7817e9c-ea15-43e9-8d10-1d81c3e5488b.jsonl) |
| 7 | 10 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 12.424 | `684940a5-aca7-4ccc-abb6-0a852726cd1c` | [684940a5-aca7-4ccc-abb6-0a852726cd1c.jsonl](logs/684940a5-aca7-4ccc-abb6-0a852726cd1c.jsonl) |
| 8 | 1 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 12.926 | `991fa4ec-8f23-4bd1-9deb-140c483923bd` | [991fa4ec-8f23-4bd1-9deb-140c483923bd.jsonl](logs/991fa4ec-8f23-4bd1-9deb-140c483923bd.jsonl) |
| 9 | 2 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 457 | $0.00307275 | 13.357 | `1d72172a-cef8-4049-8c6f-4059d756b465` | [1d72172a-cef8-4049-8c6f-4059d756b465.jsonl](logs/1d72172a-cef8-4049-8c6f-4059d756b465.jsonl) |
| 10 | 8 | Verified pre-submit | 18/18 | 18 | 1 | 1355 / 481 | $0.00318075 | 9.141 | `088b988e-ce2a-409f-9e3f-2a09751a5cfc` | [088b988e-ce2a-409f-9e3f-2a09751a5cfc.jsonl](logs/088b988e-ce2a-409f-9e3f-2a09751a5cfc.jsonl) |

The batch recorded **1 distinct attempted action sequence(s)**. Identical sequences are grouped below, with each attempt’s raw outcomes retained in its own log.

- Attempts 1, 2, 3, 4, 5, 6, 7, 8, 9, 10 — `fill first_name` → `fill last_name` → `fill email` → `select country` → `fill phone` → `select city` → `fill linkedin_url` → `fill github_url` → `select time_zone` → `select bc_or_ontario_residence_status` → `select canada_work_authorized` → `select employment_restrictions` → `select comfortable_with_salary_range` → `select referral_source` → `check acknowledge_application_policy` → `select recording_fraud_detection` → `select recording_evaluation_and_training` → `upload resume_path`.

Known estimated cost across the ten learning attempts was **$0.03077025**.

## Winner and fresh replay

**Attempt 3 won.** It tied the runner-up on action count and ranked ahead on estimated cost ($0.00300750 vs. $0.00307275). The workflow is saved in SQLite as `ec936b6e-7369-44a9-9694-042dfe48c9c1`.

Replay loaded that exact ID in a separate CLI invocation. It reported **18/18 verified fields**, **0 model calls**, **0 tokens**, and **7.558 seconds**. Outcome was `verified_pre_submit`. Replay JSONL is [b16fa6a4-a011-4fd6-9d33-0ce0486817a3.jsonl](logs/b16fa6a4-a011-4fd6-9d33-0ce0486817a3.jsonl).

Token reduction versus the winning learning run was **100%** (1,725 → 0).

## Automatic winner lookup

The ten attempts were registered in SQLite under the same application key. Automatic replay selected Attempt 3 without a workflow ID, verified 18/18 fields, and used zero model calls. [Automatic replay JSONL](logs/9cabe028-2bc3-4465-b089-a11f4fd1de05.jsonl). Historical workflow IDs remain usable.
