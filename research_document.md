# Self-Learning Web Agent

**Final-round research report · Godwin Odenigbo · December 2026**

A verified Greenhouse replay used **0 tokens versus 4,032 on the winning learning run**. Automatic transfer to a different company on Greenhouse also used **0 tokens**, with every required answer correct. The less compatible Planet form remained incomplete and exceeded the token budget. [Source learning](logs/684d9eb7-b470-42b4-b9f3-789748af2624.jsonl) · [Repeat](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl) · [Automatic transfer](logs/5d5715a6-8fe9-4e27-915d-243da71e07eb.jsonl) · [Planet](cross_company_transfer_evidence.md)

## 1. Where the tokens go

In the measured AI-every-field baseline, Greenhouse used **18,297 tokens across 18 calls**. Inputs accounted for **17,476 tokens (95.5%)**. Each call sent instructions, profile-key types, and the live field label, control type, and choices. The winning learning run batched its field decisions into one call at **3,485 input and 547 output tokens**. Browser execution and readback then used no model tokens, as the zero-call replay confirms. [Baseline](logs/44af12c0-8fab-4386-8b81-bfab2ad519c6.jsonl) · [Learning](logs/684d9eb7-b470-42b4-b9f3-789748af2624.jsonl) · [Replay](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl)

Unmatched questions can add generation and review calls. On Planet, field planning consumed **1,049 tokens**, answer generation **1,514**, and answer review **799**. Its browser accepted one unsupported answer, so the independent audit excluded that answer and scored **7/11**. [Planet raw log](logs/fa79ef94-ac54-4eeb-bfb4-1442efdf7833.jsonl) · [Answer key and audit](cross_company_transfer_evidence.md)

## 2. Learn from results and pick a winner

Learning records live controls, profile mappings, and verified transitions in SQLite. The browser checks each fill and the final pre-submit state before the workflow becomes eligible for reuse. Attempts retain outcomes, including failures. The ranking prefers verified success, then fewer actions, lower known cost, and shorter time, with attempt order breaking ties. Workflow mappings are shared across profiles, while private answers stay scoped to the profile. Jordan replayed the same workflow with **18/18 correct** and zero model calls, including profile-specific work-authorization and employment-restriction answers. [Best-of-ten and independent key](greenhouse_benchmark_results.md) · [Jordan audit](scored_experiment_checklist.md) · [Jordan replay](logs/cf57985f-47d7-4b75-8a4a-5a43b6510f96.jsonl)

Five of ten Greenhouse attempts completed. Those five shared the same 18-action sequence. Attempt 8 won at **$0.00282885** and **11.619 seconds**, the fastest among the equally priced successful attempts. A separate replay automatically selected its workflow. [Ten-attempt ranking](greenhouse_benchmark_results.md) · [Automatic winner selection](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl)

A separate run on forms inspected for full profile coverage completed **10/10** Vercel attempts. Both profiles replayed Vercel and the workflow transferred to Bee Genius with **zero tokens**. [Profile-covered benchmark](benchmark_results.md)

<!-- pagebreak -->

## 3. Decide when a task is similar enough

Replay first looks for a verified winner for the posting. For a new posting, it ranks same-ATS candidates by compatible required fields on the first page, then total matches and unmatched source fields. Matching checks normalized labels, widget types, available options, and usable profile data. Narrow aliases cover known wording variants such as “Github profile” → “Github.” Unmatched questions go through the learning pipeline. [Candidate ranking and reuse log](logs/5d5715a6-8fe9-4e27-915d-243da71e07eb.jsonl)

In a fresh benchmark database with a Greenhouse source workflow and no Vercel history, the agent chose the Greenhouse Software workflow, reused **7/7 required fields plus the optional résumé**, and saved a Vercel workflow with **0 calls**. A fresh Vercel replay also used zero tokens. Earlier runs with the original profile showed the limits of reuse. Planet remained incomplete, and Clutch’s reworded Canadian authorization question needed a model mapping. [Transfer and Planet audit](cross_company_transfer_evidence.md) · [Fresh Vercel replay](logs/8c5b51d4-a8f3-4c16-9b78-13f8830b6800.jsonl) · [Clutch](logs/02ee5b32-09df-41b1-9960-433fc843bf6e.jsonl)

## 4. Repair a changed form

A controlled fixture renamed and moved a required field at the same URL. Default replay detected the mismatch, reopened the form, reused the unchanged mapping, and sent only the changed field to the model. Repair verified **2/2 fields** with **456 tokens** and saved a revision. A variant with a failing browser constraint preserved the previous winner. Fresh replay selected the repaired revision and verified **2/2** with **0 tokens**. [Repair](logs/abdd63ba-e971-44a0-8017-056e013ef1ba.jsonl) · [Rejected repair](logs/e3fbdc9c-8dc3-4606-91b9-d112feb12d71.jsonl) · [Repaired replay](logs/8fc5687e-d214-4a6e-9140-91cfbc8436b5.jsonl)

## 5. Measured cost and correctness

| Case | Audited answers | Calls | Tokens | Est. USD | Seconds |
| --- | ---: | ---: | ---: | ---: | ---: |
| Greenhouse AI every field [log](logs/44af12c0-8fab-4386-8b81-bfab2ad519c6.jsonl) | 18/18 | 18 | 18,297 | $0.0153327 | 28.513 |
| Greenhouse first learn, winning attempt [log](logs/684d9eb7-b470-42b4-b9f3-789748af2624.jsonl) | 18/18 | 1 | 4,032 | $0.00282885 | 11.619 |
| Greenhouse fresh repeat [log](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl) | 18/18 | 0 | 0 | $0 | 7.227 |
| Vercel AI every field [log](logs/5cc73f81-c2e5-4932-a6a3-4324642ac12e.jsonl) | 7/7 + résumé | 8 | 8,805 | $0.00778875 | 15.035 |
| Vercel automatic transfer [log](logs/5d5715a6-8fe9-4e27-915d-243da71e07eb.jsonl) | 7/7 + résumé | 0 | 0 | $0 | 6.226 |

Both completed repeat cases met the **95% reduction target**. Vercel transfer used **100% fewer tokens** than the Greenhouse learning run and Vercel’s own baseline. The reported correctness comes from independently checking the saved mappings against the expected answers and verifying browser readback. [Greenhouse answer key](scored_experiment_checklist.md) · [Vercel answer key](cross_company_transfer_evidence.md)

<!-- pagebreak -->

## 5. Monthly API cost projections

The scenarios multiply the measured Greenhouse per-run results by monthly volume. They assume every application follows that row’s scenario and observed API pricing, including any provider prompt-cache discounts. Hosting and browser costs are excluded. Live traffic will mix first runs, compatible repeats, and repairs. [First run](logs/684d9eb7-b470-42b4-b9f3-789748af2624.jsonl) · [Repeat](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl) · [Repair](logs/abdd63ba-e971-44a0-8017-056e013ef1ba.jsonl)

| Scenario | Tokens per app | Est. USD per app | 1,000 apps/month | 100,000 apps/month |
| --- | ---: | ---: | ---: | ---: |
| AI every field [log](logs/44af12c0-8fab-4386-8b81-bfab2ad519c6.jsonl) | 18,297 | $0.0153327 | 18.297M · $15.33 | 1.8297B · $1,533.27 |
| First learning run [log](logs/684d9eb7-b470-42b4-b9f3-789748af2624.jsonl) | 4,032 | $0.00282885 | 4.032M · $2.83 | 403.2M · $282.89 |
| Verified repeat [log](logs/79b5cf48-4069-48eb-9306-f4f13e5177e5.jsonl) | 0 | $0 | 0 · $0 | 0 · $0 |

**Project API spend estimate: $0.475552** across **366 logged model calls** and **461,262 tokens**. This sums per-call USD entries in 251 local JSONL files, including failed and exploratory runs. Ten older entries record input and output separately, so their totals were derived by addition. The estimate has not been reconciled to provider billing. [Run logs](logs/)

## 6. Week-one and month-one roadmap

**Week 1.** Design the PostgreSQL schema and build a migration from the prototype’s SQLite store. Give users, profiles, work history, résumés, and private answers stable IDs and explicit ownership. Make the database the primary place to edit profile data, with JSON for importing and exporting. Build a first web UI to edit a profile, upload a résumé, start a dry run, and answer questions when a run needs input. Add independent answer-key tests for wording changes, jurisdiction, and unsupported compound questions. Build a fixture with two valid paths to test winner selection. [Second-profile replay](logs/cf57985f-47d7-4b75-8a4a-5a43b6510f96.jsonl) · [Clutch gap](logs/02ee5b32-09df-41b1-9960-433fc843bf6e.jsonl) · [Planet audit](cross_company_transfer_evidence.md)

**Month 1.** Deploy PostgreSQL with migrations, backups, and tenant-scoped access, and store résumé files in private object storage. Version shared workflow templates and record runs and model usage separately from user-owned answers. Run isolated Chromium workers behind a queue with per-site concurrency limits, bounded retries, and idempotent run IDs. Extend the UI with live progress, a pre-submit review, and run history. Track audited accuracy, completion rate, p95 latency, how often transfer needs AI, and monthly cost including failures and repairs. Expand the held-out benchmark to cover option changes, extra pages, and account gates. Use those results to calibrate when the agent should reuse a workflow or learn from scratch. [Best-of-ten results](benchmark_results.md) · [Two-page replay](logs/c0e4d56e-7a7f-4f9f-8b79-06196d8e9da6.jsonl) · [Workday blocker](logs/2a64c0b3-52fb-40c5-abd2-f5e5cf1b93ee.jsonl)
