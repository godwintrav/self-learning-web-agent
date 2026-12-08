# December 8 Benchmark — Consolidated Avery and Jordan Profiles

The active inputs are `data/profiles/avery.json` and `data/profiles/jordan.json` with their synthetic résumés. These are the fuller profiles previously stored under the `-rich` filenames. Both retain the original Greenhouse answer keys. GitHub and LinkedIn values are read from the consolidated profile. The original frozen inputs stay in the local `data/profile-archive/` for reproducing earlier runs.

The experiment used a fresh database at `data/database/benchmark-2026-12-08.db` and a fresh Chromium context per invocation. Up to three independent learning or baseline processes ran concurrently. The source was the [Greenhouse Software Engineer form](https://job-boards.greenhouse.io/greenhouse/jobs/8214721), and the target was the [Vercel Software Engineer, Platform form](https://job-boards.greenhouse.io/vercel/jobs/6195280004). Vercel had no saved workflow in the experiment database before transfer. All completed runs stopped before final Submit.

## Answer key and scoring

The [Greenhouse answer key](greenhouse_answer_key.md#greenhouse-answer-key) defines eighteen controls. The audit checked field labels and verified mappings against those keys. Avery answers **Yes** to Canadian work authorization and **No** to employment restrictions. Jordan answers **No** and **Yes**, respectively. The Vercel [answer key](cross_company_transfer_evidence.md#second-held-out-target-and-answer-key) covers seven required fields plus the optional résumé, so its combined audit denominator is eight. Missing or unverified answers score zero.

## Best of ten

Rank by verified pre-submit success, fewer actions, known cost, lower estimated cost, lower elapsed time, then attempt order. The ten runs recorded **3** distinct attempted sequences, with **1** among the **5** completed attempts. The winner was **learn-08**, workflow `874db31a-31f6-4553-a0ba-7a10cba4aecc`. Its cost tied the other cheapest successful attempts, and it took the least time among those ties. SQLite reused the same stored workflow for equivalent paths. Estimated cost across the ten attempts was **USD 0.03881460**.

| Rank | Run | Outcome | Audited | Actions | AI calls | Input / output | Tokens | Est. USD | Seconds | Workflow | Log | Unanswered |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| 1 | learn-08 | verified_pre_submit | 18/18 | 18 | 1 | 3,485 / 547 | 4,032 | 0.00282885 | 11.619 | 874db31a-31f6-4553-a0ba-7a10cba4aecc | [JSONL](logs/684d9eb7-b470-42b4-b9f3-789748af2624.jsonl) | — |
| 2 | learn-04 | verified_pre_submit | 18/18 | 18 | 1 | 3,485 / 547 | 4,032 | 0.00282885 | 12.053 | 874db31a-31f6-4553-a0ba-7a10cba4aecc | [JSONL](logs/874db31a-31f6-4553-a0ba-7a10cba4aecc.jsonl) | — |
| 3 | learn-10 | verified_pre_submit | 18/18 | 18 | 1 | 3,485 / 547 | 4,032 | 0.00282885 | 12.111 | 874db31a-31f6-4553-a0ba-7a10cba4aecc | [JSONL](logs/70a676e3-be8c-499e-b357-f092b6c32ef3.jsonl) | — |
| 4 | learn-03 | verified_pre_submit | 18/18 | 18 | 1 | 3,485 / 571 | 4,056 | 0.00518325 | 16.072 | e0dc906b-2176-4637-9fbf-705c3bb7bcde | [JSONL](logs/e0dc906b-2176-4637-9fbf-705c3bb7bcde.jsonl) | — |
| 5 | learn-02 | verified_pre_submit | 18/18 | 18 | 1 | 3,485 / 571 | 4,056 | 0.00518325 | 16.466 | e0dc906b-2176-4637-9fbf-705c3bb7bcde | [JSONL](logs/2273211e-11e7-4f36-ba77-52a32acd0099.jsonl) | — |
| 6 | learn-09 | incomplete | 16/18 | 16 | 2 | 6,715 / 558 | 7,273 | 0.00322725 | 14.061 | — | [JSONL](logs/50fbb73c-c5cb-471b-9d08-19ef1e8dd945.jsonl) | Country*, Resume/CV |
| 7 | learn-06 | incomplete | 16/18 | 16 | 2 | 6,715 / 527 | 7,242 | 0.00516135 | 13.560 | — | [JSONL](logs/705da358-1d26-4775-ae1a-fba53ee98097.jsonl) | Country*, Resume/CV |
| 8 | learn-07 | incomplete | 17/18 | 17 | 2 | 6,715 / 584 | 7,299 | 0.00334425 | 11.984 | — | [JSONL](logs/79d6b94a-ddd0-4295-ad2e-a187c64e2992.jsonl) | Country* |
| 9 | learn-01 | incomplete | 17/18 | 17 | 2 | 6,715 / 584 | 7,299 | 0.00541785 | 20.134 | — | [JSONL](logs/1be146c0-5819-47d2-ae51-3abace930897.jsonl) | Country* |
| 10 | learn-05 | incomplete | 17/18 | 18 | 1 | 3,485 / 543 | 4,028 | 0.00281085 | 10.161 | — | [JSONL](logs/545dc46e-3501-4b70-8b5a-10b14dd730b4.jsonl) | Greenhouse Interview Recording Policy (Fraud Detection)* |

## Replay and baseline

| Run | Outcome | Audited | Actions | AI calls | Input / output | Tokens | Est. USD | Seconds | Workflow | Log | Unanswered |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| winner-replay | verified_pre_submit | 18/18 | 18 | 0 | 0 / 0 | 0 | 0.00000000 | 7.227 | 874db31a-31f6-4553-a0ba-7a10cba4aecc | [JSONL](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl) | — |
| jordan-replay | verified_pre_submit | 18/18 | 18 | 0 | 0 / 0 | 0 | 0.00000000 | 7.202 | 874db31a-31f6-4553-a0ba-7a10cba4aecc | [JSONL](logs/cf57985f-47d7-4b75-8a4a-5a43b6510f96.jsonl) | — |
| vercel-auto-transfer | verified_pre_submit | 8/8 | 8 | 0 | 0 / 0 | 0 | 0.00000000 | 6.226 | 5d5715a6-8fe9-4e27-915d-243da71e07eb | [JSONL](logs/5d5715a6-8fe9-4e27-915d-243da71e07eb.jsonl) | — |
| vercel-replay | verified_pre_submit | 8/8 | 8 | 0 | 0 / 0 | 0 | 0.00000000 | 4.642 | 5d5715a6-8fe9-4e27-915d-243da71e07eb | [JSONL](logs/8c5b51d4-a8f3-4c16-9b78-13f8830b6800.jsonl) | — |
| avery-baseline | verified_pre_submit | 18/18 | 18 | 18 | 17,476 / 821 | 18,297 | 0.01533270 | 28.513 | — | [JSONL](logs/44af12c0-8fab-4386-8b81-bfab2ad519c6.jsonl) | — |
| jordan-baseline | verified_pre_submit | 18/18 | 18 | 18 | 15,550 / 809 | 16,359 | 0.01530300 | 28.058 | — | [JSONL](logs/171f4ce8-20b9-487b-9a34-80c8dd64fe82.jsonl) | — |
| vercel-baseline | verified_pre_submit | 8/8 | 8 | 8 | 8,489 / 316 | 8,805 | 0.00778875 | 15.035 | — | [JSONL](logs/5cc73f81-c2e5-4932-a6a3-4324642ac12e.jsonl) | — |

Avery and Jordan's Greenhouse replays and the first Vercel transfer completed with zero model calls. Token savings were 100% against the winning first learn and each matched AI-every-step baseline. The Vercel transfer saved its own workflow, and the following replay reused it. The December 7 Planet and Clutch runs remain historical results with the earlier profile.
