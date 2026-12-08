# December 5 Run Evidence

The paired runs used the same [Greenhouse application](https://job-boards.greenhouse.io/greenhouse/jobs/8214721) and Avery synthetic profile. Learning saved workflow `0cb1a90e-b9ae-4bf1-9b3a-391776d69766` to SQLite. A separate CLI process loaded that ID and replayed it in fresh Chromium. Both runs reached the pre-submit check with browser writes blocked and the final Submit button untouched. The résumé check confirmed local file selection.

## Paired results

| Metric | Learn | Replay |
| --- | ---: | ---: |
| Verified answers / expected | 18 / 18 | 18 / 18 |
| AI calls | 1 | 0 |
| Input tokens | 1,355 | 0 |
| Output tokens | 481 | 0 |
| Total tokens | 1,836 | 0 |
| Estimated API cost (USD) | 0.00318075 | 0.00 |
| Elapsed time (seconds) | 13.926 | 6.534 |

**Token reduction was 100%** on this same-form pair, calculated as `(1 - 0 / 1836) × 100%`. Token usage came from the model response. USD is a pricing estimate. The timings include launching Chromium. These measurements cover a single paired dry run.

- [Learn JSONL](logs/0cb1a90e-b9ae-4bf1-9b3a-391776d69766.jsonl)
- [Replay JSONL](logs/c4a12183-7f21-437e-a4a4-a1ecabcdc58b.jsonl)

Each paired log records mode, outcome, elapsed time, actions, verification results, and per-call token and cost data. Unavailable usage or pricing is represented by null values with an explicit status. Raw logs are retained locally under `logs/`.

## Earlier failures and checks

| What happened | Raw records |
| --- | --- |
| Country selection, phone formatting, and city matching failed during learning development | [Country](logs/78e46e25-2a94-42ce-b076-6b328a21c37c.jsonl), [phone](logs/c976e4ee-d5ab-4a53-9009-f067b24d18f9.jsonl), [city](logs/01a348bf-a9e5-4f27-8af6-97f40ad50f2b.jsonl) |
| Learning timed out or failed to verify the résumé widget | [Timeout](logs/07071c14-e398-40bb-b3dc-93093c7e4dcd.jsonl), [file verification](logs/b94c2eb7-c2f0-44bd-95ab-f222fd9788e0.jsonl) |
| Province and work-authorization choices failed verification | [Province](logs/dd9f450e-db05-4620-825b-f1ca90dab8bc.jsonl), [work authorization](logs/2803832f-37c5-4368-ae95-c2641bd1dc7f.jsonl) |
| Earlier replay paused at the country dropdown | [Replay timeout](logs/5b28348f-ecdf-452a-ad3a-18791ad67226.jsonl) |
| Missing workflow was rejected in the CLI error-path check | [Missing workflow](logs/ca2979a2-cd96-4342-b34a-440f30b6becc.jsonl) |

LinkedIn returned HTTP 429 during the Apply click-through check. The paired runs used the verified external application URL directly.

## End-of-day update draft

Today I completed the first learn-and-replay loop on a live Greenhouse form using a synthetic profile. Both runs verified 18 of 18 field answers and stopped before Submit. Learning took 13.9 seconds, used 1,836 tokens, and cost about $0.00318. A separate replay loaded the saved workflow, took 6.5 seconds, and used zero tokens. I saved both raw logs and kept the earlier failure records. LinkedIn rate-limited the Apply check, so today's runs used the direct form URL. Next are best-of-10, the matched AI-every-step baseline, and replay on a second profile and company.
