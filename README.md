# Near-Zero Web Agent

A Python browser agent that learns application-form workflows once, reuses them deterministically on similar forms, and invokes an LLM only for genuinely unfamiliar fields or recovery.

## Quick start

Use the included synthetic Avery and Jordan profiles and résumés in
`data/profiles/`. A fresh checkout starts without a workflow database. The
agent creates `data/database/agent.db` on the first run.

Copy the example environment file and set `OPENAI_API_KEY` for the model
calls used during learning:

```bash
cp .env.example .env
```

## Run in Docker

Install Docker with the Compose plugin. From the repository root, create
`.env` as shown above, set `OPENAI_API_KEY`, and build the image once:

```bash
./nzwa-docker build
```

Learn or reuse a workflow with the bundled synthetic Avery profile:

```bash
./nzwa-docker apply 'https://job-boards.greenhouse.io/vercel/jobs/6195280004' \
  --profile data/profiles/avery.json --interactive
```

After a successful first run, run the same command again or request replay
explicitly:

```bash
./nzwa-docker replay 'https://job-boards.greenhouse.io/vercel/jobs/6195280004' \
  --profile data/profiles/avery.json
```

The launcher reads `.env`, mounts profiles and résumés read-only, and keeps
the workflow database in `data/database/` and raw logs in `logs/` on your
machine. A fresh checkout creates an empty database on the first run.
The CLI prints the outcome, verified field count, token usage, and log path.
The agent stops before final **Submit**.

Chromium runs headless in Docker. `--interactive` enables terminal
questions. Use the local setup for browser sign-in and visible handoffs.

## Local setup

Install Python 3.11 or newer and `uv`, then run:

```bash
uv sync
uv run playwright install chromium

HEADLESS=false uv run nzwa apply \
  'https://job-boards.greenhouse.io/vercel/jobs/6195280004' \
  --profile data/profiles/avery.json --interactive
```

Use `uv sync --extra dev` to install development tools.

## Testing

From the repository root, install the test dependencies and run the unit suite:

```bash
uv sync --extra dev
uv run pytest -q
```

To run just the workflow store tests:

```bash
uv run pytest -q tests/unit/test_workflow_store.py
```

The unit tests use temporary SQLite databases and mocks. They run without
Chromium, live job sites, or an API key.

## Architecture

- `browser/` manages Playwright Chromium and inspects visible controls.
- `models/` validates page, field, and workflow data.
- `memory/` stores workflows, profiles, and private answers in SQLite.
- `engine/` learns, replays, transfers, and repairs form workflows.
- `llm/` plans mappings and generates or verifies answers through OpenAI.
- `observability/` records run events and token and cost estimates in JSONL.

## Inspect a page

```bash
uv run nzwa inspect https://example.com
```

The browser runs in its own Playwright-managed Chromium instance. Use only test accounts and test data.

## Fill a job application

```bash
HEADLESS=false uv run nzwa apply '<job-url>' --profile data/profiles/avery.json --interactive
```

`apply` replays a known posting, repairs a changed form, or picks a compatible
workflow from the same ATS. If it finds no compatible workflow, it learns the
form from scratch. It stops before final Submit.

Use `--interactive` to answer unsupported required questions in the terminal.
Confirmed answers are saved privately after browser verification and reused
when applicable. You can also use this flag with `learn` or `replay`.

### Reuse a browser sign-in

```bash
uv run nzwa login 'https://www.linkedin.com/login' --session linkedin
HEADLESS=false uv run nzwa apply '<linkedin-job-url>' --profile data/profiles/avery.json --session linkedin --interactive
```

Sign in manually in the dedicated Chromium window. Keep the window open and
confirm the save in the terminal after Chromium shows you are signed in.
Repeat the login command when the session expires. For an employer portal,
use its sign-in URL and a separate session name. On a LinkedIn job listing,
the agent follows a single Apply link with a verifiable external destination.
Use `--interactive` for the browser handoff if LinkedIn shows a sign-in screen,
Easy Apply, or an Apply control without a verifiable destination.

Session files in `data/browser-sessions/` contain credentials such as cookies
and stay local and Git-ignored. Application runs load a copy of the saved sign-in
into an isolated browser and keep the dry-run request guard in place.

## Learn an application

```bash
HEADLESS=true uv run nzwa learn 'https://job-boards.greenhouse.io/greenhouse/jobs/8214721' \
  --profile data/profiles/avery.json
```

Use a local JSON test profile and configure OpenAI in `.env`. The command maps
fields from the live form, verifies values against the browser, and saves the
workflow to SQLite when it reaches the final submit control. Browser write
requests are blocked during this dry run. A résumé check confirms selection
in the browser. The run summary and JSONL log report field checks and model
usage.

### Local test data

- Use `data/profiles/avery.json` and `data/profiles/jordan.json` for demos and benchmarks.
- The résumé files sit next to their profiles. Keep job-description overrides in `data/job-contexts/`.
- Historical profile inputs and legacy answer-cache backups stay in the local, ignored `data/profile-archive/`. See the [benchmark results](benchmark_results.md) for learning, replay, and cross-company transfer with the consolidated profiles.

Profiles, private answers, and workflows share the local `data/database/agent.db` database.
To register a profile ID or refresh an imported profile after editing its JSON, run:

```bash
uv run nzwa import-profile data/profiles/avery.json --profile-id avery
```

Existing `--profile path/to/profile.json` commands still work and refresh that profile in
SQLite. Import copies any older answer cache alongside the JSON. Résumés stay on disk.

### Profile facts and draft answers

Use the local synthetic profiles `data/profiles/avery.json` and
`data/profiles/jordan.json` as the demo and benchmark inputs. Store a supplied
experience fact as a complete first-person sentence under a descriptive
`fact_*` key, such as `fact_python_api_experience`. Keep explicit preferences
and attestations in their own keys. Set
`acknowledge_candidate_privacy_notice` to allow routine candidate privacy
notice acknowledgments. The explicit `consent_to_candidate_demographic_data_processing`
preference covers equivalent candidate survey consent checkboxes, including
controls revealed after another answer. A location question uses `city`. When the form offers
**Other** and an unambiguous follow-up, the agent can select Other and fill
the city there.

On learning, the model may choose up to three relevant fact keys for an
unfamiliar factual experience question. The executor joins the corresponding
sentences from the local profile and verifies the field in Chromium. The model
receives keys and types. SQLite and logs record the recipe's keys without the
draft text. Replay rebuilds the answer from the selected profile without a
model call. Missing required facts or explicit answers are reported at the end. The
agent fills the other fields and records an incomplete run.

### Generate and reuse answers for unfamiliar questions

When a required field remains unresolved, `learn` can batch those questions
with public job context and profile evidence. The model proposes answers with
source keys. A second model call reviews supported proposals, and Chromium
checks the accepted value after filling. Unsupported questions appear in the
incomplete-run summary.

Verified generated answers and confirmed terminal answers are stored in the
`private_answers` table, keyed by profile ID. The shared workflow records which field uses the cache.
Reuse is scoped to the profile contents, job, question, control type, and options.
A replay with a valid cache entry uses it directly. If a different profile has
no cached answer for a saved generated step, replay batches generation and
verification against that profile and caches successful answers separately.

Verified open answers can also produce a reusable template. For recognized
motivation questions and equivalent experience questions about the same topic,
the private cache can reuse the template on a new posting and substitute
`{company}` and `{role}` from that posting. Other questions may still need a
mapping call. Employer-specific facts such as prior employment and sponsorship
remain scoped to the corresponding job or jurisdiction.

Use a public employer posting URL to let the CLI capture the job details
before following **Apply**. When opened directly on a form, the CLI can also
look for the matching public overview on separate `/apply` and `/application`
routes. A posting and its application form use the same saved workflow when
they resolve to the same application URL.

```bash
HEADLESS=false uv run nzwa learn 'https://apply.workable.com/fable-1/j/2535E7A852/' \
  --profile data/profiles/avery.json
```

Job pages that omit details can use `--job-context data/job-contexts/fable-job-context.json` as an
override. The JSON can supply `company`, `role`, `country`, and `description`
from the original posting. Use the same override when replaying.

### Answer missing required fields interactively

```bash
HEADLESS=false uv run nzwa learn 'https://apply.workable.com/fable-1/j/2535E7A852/' \
  --profile data/profiles/avery.json --interactive
```

With `learn --interactive`, Chromium stays open while the CLI asks for
unanswered required fields that it can identify. Choose an option by number,
enter yes or no for a checkbox, or supply text, a number, or a local file
path. Enter skips a question. The CLI previews each answer before filling it.

After browser verification, confirmed answers are stored in the private
profile cache for the matching job and field. A confirmed behavioral story
can also reuse its existing story intent across equivalent questions.
Unattended runs report missing fields and finish as incomplete. Final Submit
stays untouched.

## Replay a saved workflow

Replay uses the active winner for the application URL. Pass `--workflow-id`
to reproduce a specific earlier run.

```bash
HEADLESS=true uv run nzwa replay 'https://job-boards.greenhouse.io/greenhouse/jobs/8214721' \
  --profile data/profiles/avery.json
```

SQLite keeps one reusable workflow per exact instruction fingerprint and
one attempt record per learning run. It ranks verified attempts for the
active form layout by fewer actions, lower known cost, and shorter time,
with attempt registration order as the final tie-breaker. URL lookup
ignores recognized tracking parameters and retains job identifiers.

Replay checks live controls before filling and automatically attempts a repair
when a required field changes. A verified repair can activate a new workflow
revision for the same URL. Earlier workflows and attempts remain available.

## Transfer a workflow to a similar form

Run `nzwa replay <target-url> --profile <profile>`. When the posting has no saved
winner, replay ranks verified workflows from the same ATS by compatible fields
and options on the first page. Greenhouse candidates can come from other
companies' boards. Replay verifies reused mappings and sends remaining fields
through the learning pipeline. A successful pre-submit check saves a workflow
for the target URL. Use `--transfer-from <workflow-id>` to choose a specific
source. If no compatible source exists, run `learn` to start from scratch. See the [cross-company experiment](cross_company_transfer_evidence.md)
for the answer keys and measured results.

## Repair a changed form

Run `nzwa replay <url> --profile avery` to replay the active workflow. If the form
has changed, replay automatically opens a fresh page, reuses matching mappings,
and sends unmatched fields through the learning pipeline. The verified form
becomes the active revision. If verification fails, the previous winner stays
active. Use `--no-repair` to stop on drift. An explicit `--workflow-id` pins
replay to that saved workflow.

Run `uv run python experiments/repair_fixture.py` to reproduce a field rename
and layout change on a local form. The fixture uses a temporary database,
the configured model, and separate JSONL logs. It checks that a rejected repair
leaves the winner in place and that replay after repair uses zero model calls.

## Measure the AI-every-field baseline

```bash
HEADLESS=true uv run nzwa baseline 'https://job-boards.greenhouse.io/greenhouse/jobs/8214721' \
  --profile data/profiles/avery.json
```

Baseline requests a fresh model mapping for each required field and résumé
control. It uses the same executor, validation, and pre-submit stop as
learning and replay. Unresolved fields can receive extra model calls for
generation and verification. Baseline runs keep their JSONL evidence and
leave workflow storage and private answer caches untouched.

## Multi-page forms

Learning verifies the current page before clicking an unambiguous **Next** or
**Continue** control. A verified change in the URL path, headings, or visible
form step allows it to continue. Replay checks each saved transition and stops
if the next page differs. A visible final **Submit** control ends the run
without a click. Set `MAX_APPLICATION_PAGES` to override the default limit
of ten.

This works for intermediate steps that can advance under the dry-run network
rules. A site that requires sign-in or a server write to advance needs a
separate test setup.

## Safety boundary

Use only synthetic test profiles and résumés for dry runs. The agent stops
before the final Submit control and blocks browser write requests during the
run. Legal declarations and other sensitive attestations require an explicit
answer.

## Evidence discipline

Each experiment should produce an immutable run record with timestamps, model/provider, input/output tokens, estimated or reported cost, actions, outcome, and artifact paths. Do not fabricate metrics: report only measured results.
