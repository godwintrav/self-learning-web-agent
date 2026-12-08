# December 7 Cross-Company Transfer

## Protocol and answer key

Company A is the [Greenhouse Software Engineer form](https://job-boards.greenhouse.io/greenhouse/jobs/8214721). Use Attempt 3 from [best-of-ten](original_best_of_ten.md), workflow `ec936b6e-7369-44a9-9694-042dfe48c9c1`, with 1,725 tokens in the [source learning log](logs/ec936b6e-7369-44a9-9694-042dfe48c9c1.jsonl). The largest whole-token count at 95% savings is 86.

Company B is [Planet's Senior Software Engineer, Platform](https://job-boards.greenhouse.io/planetlabs/jobs/8396492). It was inspected in Chromium before any model-assisted run. These runs used the original frozen Avery JSON, now at `data/profile-archive/avery-frozen.json`. Use a fresh Chromium context per invocation and stop before Submit.

| Required answer | Expected value or resolution |
| --- | --- |
| First name | Avery |
| Last name | Example |
| Email | Frozen profile email |
| Country dialing selector | Canada +1 |
| Phone | Frozen profile phone digits |
| Location (City) | Toronto, Ontario, Canada |
| Resume/CV | Frozen profile résumé file |
| How did you first hear about Planet before applying for this position? | Unavailable. The profile says LinkedIn but gives neither Planet-specific history nor the LinkedIn channel. |
| How did you find this position? | Unavailable. The profile's generic LinkedIn answer gives no Planet-specific channel. |
| Have you previously worked for Planet or any Planet subsidiary? | Unavailable. The frozen profile has no employer history or attestation. |
| Residence or established permanent residence in the listed countries or territories | Unavailable. Toronto establishes the profile's current city but does not answer the compound permanent-residence question. |

Score the 11 required answers including the résumé. Count unavailable, missing, or unsupported answers as failures. Audit the successful controls against profile keys and independent expectations. Browser readback of an unsupported answer earns no credit.

## Second held-out target and answer key

The [Vercel Software Engineer, Platform](https://job-boards.greenhouse.io/vercel/jobs/6195280004) form was inspected with Chromium before transfer or baseline. It has seven required fields. This target tests whether the agent can reuse a mapping when the profile-link label is shorter. Use the same frozen Avery profile and Greenhouse source. Vercel does not require the optional résumé, but the comparison separately checks whether the provided résumé was attached. Leave optional cover letter, LinkedIn, and website empty.

| Control | Expected value |
| --- | --- |
| First Name | Avery |
| Last Name | Example |
| Email | Frozen profile email |
| Country dialing selector | Canada +1 |
| Phone | Frozen profile phone digits |
| Location (City) | Toronto, Ontario, Canada |
| Github | Frozen profile GitHub URL, under `github_url`. Company A labels this control “Github profile”. |
| Resume/CV (optional) | Frozen profile résumé file |

## Results

| Run | Outcome | Audited answers | Actions | AI calls | Input / output tokens | Total tokens | Estimated USD | Seconds | Raw JSONL |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | --- |
| Greenhouse source learn, Attempt 3 | Verified pre-submit | 18/18 | 18 | 1 | 1,268 / 457 | 1,725 | 0.00300750 | 21.634 | [Source](logs/ec936b6e-7369-44a9-9694-042dfe48c9c1.jsonl) |
| Planet transfer, first attempt | Incomplete | 7/11 | 9 | 3 | 3,151 / 211 | 3,362 | 0.00331275 | 19.479 | [Transfer](logs/fa79ef94-ac54-4eeb-bfb4-1442efdf7833.jsonl) |
| Planet AI-every-step | Incomplete | 7/11 | 10 | 14 | 10,821 / 532 | 11,353 | 0.01050975 | 25.100 | [Baseline](logs/b5d7f7e4-c68c-4aee-844d-aea70e37b161.jsonl) |
| Vercel final transfer, isolated database | Verified pre-submit | 7/7 + résumé | 8 | 0 | 0 / 0 | 0 | 0 | 5.009 | [Transfer](logs/1480941b-a1f0-4c7e-8101-ff67a9e694fb.jsonl) |
| Vercel AI-every-step | Verified pre-submit | 7/7 + résumé | 8 | 8 | 5,985 / 322 | 6,307 | 0.00455535 | 15.828 | [Baseline](logs/46bbfe67-458a-4cf1-b1dd-cb31f0b5905a.jsonl) |
| Vercel fresh replay after transfer, main database | Verified pre-submit | 7/7 + résumé | 8 | 0 | 0 / 0 | 0 | 0 | 5.621 | [Replay](logs/f6fb3b68-96c8-45d4-b002-98933043295e.jsonl) |

Vercel passed with 100% token savings versus both the 1,725-token source learning run and the 6,307-token matched baseline. The final transfer ran with a database seeded only with the original Greenhouse workflow, so it had no Vercel workflow or answer cache. It reused all eight mappings and created workflow `1480941b-a1f0-4c7e-8101-ff67a9e694fb` in that database. The [main-database transfer](logs/ccbc6628-fc9f-461d-8f78-3ac65916abe8.jsonl) produced the same zero-token result and the fresh replay selected its target workflow `00803465-5434-4952-8091-a4e1cbaada9c`.

Planet reused seven mappings. The original transfer also attached the résumé to an optional cover-letter control, and both modes filled an unsupported answer about permanent residence. Those browser readbacks were excluded from the accuracy score. Two preliminary Vercel runs exposed the same cover-letter issue and an unnecessary model call caused by missing country options in the source workflow. The final run used the fixes. [First Vercel transfer](logs/94e6af1d-0b8a-49f6-8c78-09b0bb40ae69.jsonl) · [Second Vercel transfer](logs/00803465-5434-4952-8091-a4e1cbaada9c.jsonl)

All completed runs stopped at pre-submit. The result demonstrates transfer on a compatible same-ATS form, with Planet as a measured failure on employer-specific questions.

## Automatic source selection

A separate database was seeded with four verified workflows on different Greenhouse company boards. It had no Vercel workflow or cached answers. Ordinary `replay` ranked the candidates by compatible required fields on Vercel's first page. Greenhouse matched all seven required fields and the optional résumé. MongoDB and AutoScout24 each matched six required fields, and Flodesk matched three.

Replay automatically chose the original Greenhouse workflow and verified **7/7 required answers plus the résumé**, with **0 model calls, 0 tokens, and $0** in 9.681 seconds. A fresh replay automatically loaded the newly saved Vercel workflow `c9db6dea-035f-45d2-9306-3e227aed3143` and verified the same eight controls with zero tokens in 5.067 seconds. [Automatic transfer](logs/c9db6dea-035f-45d2-9306-3e227aed3143.jsonl) · [Fresh replay](logs/a3840cc4-b310-49ba-8631-617f62b34638.jsonl)
