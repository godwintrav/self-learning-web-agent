# Benchmark Results — Learning, Replay, and Cross-Company Transfer

I inspected both forms in Chromium before running the model. This experiment uses the consolidated synthetic Avery and Jordan profiles and scores forms whose questions can all be answered from those profiles. Country means the phone country dropdown. The browser stops before final Submit.

| Posting | Controls and independent expected sources |
| --- | --- |
| [Vercel Software Engineer, Platform](https://job-boards.greenhouse.io/vercel/jobs/6195280004) | Seven required fields use `first_name`, `last_name`, `email`, `country` (Canada +1), `phone`, `city` (Toronto, Ontario, Canada), and `github_url`. The optional résumé uses `resume_path` and counts separately in the eight-control audit. |
| [Bee Genius AI/Machine Learning Engineer](https://job-boards.greenhouse.io/beegenius/jobs/4282920005) | First name, last name, email, and résumé use `first_name`, `last_name`, `email`, and `resume_path`. |

Run ten Vercel learns, select the best verified run in a separate database, replay with each profile, transfer the winner to Bee Genius, then run matched AI-every-field baselines. Each run has a fresh Chromium context. A missing, wrong, or unverified answer counts as a failure even if the profile contains it.

Frozen input hashes for this experiment

- `data/profiles/avery.json` · `8750e42381bb4f1f191f87542a87bd8543a93d531cd80e8689082f6f09f3f010`
- `data/profiles/jordan.json` · `c37b917dfba7e5b05395f3fe2ee91dae8bef1abbc01376f4e7448369dac702c8`
- `data/profiles/avery-resume.txt` · `13566a88de6716c0ad3197efa192a8e8feed35367bf3e7b99de47c655c9afcbf`
- `data/profiles/jordan-resume.txt` · `e7ea0a26ad70fc93c1a094f5a39e0770db7dc8ad182d84890eec67cc9eb1485d`

## Results

The batch used a fresh SQLite database at `data/database/benchmark-profile-covered-2026-12-08.db`. Up to three independent processes ran concurrently. Rank verified pre-submit first, then fewer actions, lower known API cost, shorter elapsed time, and attempt number. **10/10** runs verified all eight Vercel controls. All ten followed the same action sequence. The winner was **learn-10**, workflow `fd9de284-a9e7-42de-bba4-a35637d5c380`. Estimated cost across the ten attempts was **USD 0.01474500**.

| Rank | Run | Outcome | Audited | Actions | Calls | Input / output | Tokens | Est. USD | Seconds | Workflow | Log | Unanswered |
| ---: | --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| 1 | learn-10 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 6.382 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/db650320-4020-40bf-bef7-90efbc0c41a1.jsonl) | — |
| 2 | learn-09 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 6.452 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/15da94e8-b10b-43c9-9411-e192fd035752.jsonl) | — |
| 3 | learn-07 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 6.719 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/2513fd54-15ba-4993-9163-58347b77ed7a.jsonl) | — |
| 4 | learn-08 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 7.047 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/4134c1eb-29f7-4c16-ab0f-a30cbef652f1.jsonl) | — |
| 5 | learn-05 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 7.078 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/1888a3e8-5ad4-4e66-b491-085aad114161.jsonl) | — |
| 6 | learn-04 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 7.397 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/f318efe6-5171-4613-ba4f-0b64fa7ca38d.jsonl) | — |
| 7 | learn-01 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 8.695 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/0ec1619f-8f33-4b9a-bef3-22a6d2f39688.jsonl) | — |
| 8 | learn-03 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00129900 | 8.702 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/6cbfead5-8ba0-47f6-9f44-90f4ab19c8e4.jsonl) | — |
| 9 | learn-06 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 224 | 2,952 | 0.00132600 | 7.433 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/344164c4-1318-4ee9-805e-471069c84748.jsonl) | — |
| 10 | learn-02 | verified_pre_submit | 8/8 | 8 | 1 | 2,728 / 218 | 2,946 | 0.00302700 | 8.155 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/fd9de284-a9e7-42de-bba4-a35637d5c380.jsonl) | — |

| Run | Outcome | Audited | Actions | Calls | Input / output | Tokens | Est. USD | Seconds | Workflow | Log | Unanswered |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- | --- | --- |
| winner-replay | verified_pre_submit | 8/8 | 8 | 0 | 0 / 0 | 0 | 0.00000000 | 4.511 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/d8feb747-4dfa-4699-8433-a5566332ae74.jsonl) | — |
| jordan-replay | verified_pre_submit | 8/8 | 8 | 0 | 0 / 0 | 0 | 0.00000000 | 4.646 | fd9de284-a9e7-42de-bba4-a35637d5c380 | [JSONL](logs/6fd8e23f-d34d-4586-94ef-d7e95755ff34.jsonl) | — |
| bee-auto-transfer | verified_pre_submit | 4/4 | 4 | 0 | 0 / 0 | 0 | 0.00000000 | 1.121 | 3d4aad0c-063e-4b09-8e8a-9143276fd631 | [JSONL](logs/3d4aad0c-063e-4b09-8e8a-9143276fd631.jsonl) | — |
| bee-replay | verified_pre_submit | 4/4 | 4 | 0 | 0 / 0 | 0 | 0.00000000 | 1.097 | 3d4aad0c-063e-4b09-8e8a-9143276fd631 | [JSONL](logs/0a448874-a93c-40da-83f7-d67f0330964e.jsonl) | — |
| avery-baseline | verified_pre_submit | 8/8 | 8 | 8 | 8,489 / 316 | 8,805 | 0.00631995 | 13.208 | — | [JSONL](logs/6aee4c26-c29c-4744-9f80-75fc785f184e.jsonl) | — |
| jordan-baseline | verified_pre_submit | 8/8 | 8 | 8 | 7,633 / 316 | 7,949 | 0.00567795 | 13.133 | — | [JSONL](logs/87bfe390-f54a-4fb1-a153-bf792814fb12.jsonl) | — |
| bee-baseline | verified_pre_submit | 4/4 | 4 | 4 | 3,434 / 171 | 3,605 | 0.00334500 | 5.733 | — | [JSONL](logs/d8a8324a-26ed-44e9-a2f3-2cdbb7fc5ea8.jsonl) | — |
