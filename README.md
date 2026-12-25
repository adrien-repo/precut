# PreCut

Website: https://adrienlafeuille.com/precut/

Notebook: https://github.com/adrien-repo/precut/blob/main/precut_test_drive.ipynb

**Cut over before your model is cut off.** PreCut checks if the AI models in your code are about to retire, tests the replacement on your own real traffic before users see it, and lets you switch gradually with a one-command undo button.

```bash
pip install precut
precut demo        # try the whole loop first on stand-in models: no API key, no cost
```

![PreCut in a terminal: precut status finds a retiring model and one missing from the catalog, then precut demo rehearses the swap and flags a weak bucket hidden in a 97% average](https://raw.githubusercontent.com/adrien-repo/precut/main/docs/demo.gif)

The whole workflow, step by step, in 80 seconds: [watch the video](https://github.com/adrien-repo/precut/blob/main/docs/precut-steps.mp4).

Free and open source (MIT). Pure Python with zero extra dependencies. Your prompts and customer data stay on your computer: PreCut talks directly to your AI providers using your own API keys.

## Why PreCut?

AI providers retire old models on a strict schedule. When you swap the old model name for the suggested replacement, your app rarely throws a clean error. Instead, it breaks quietly:

- **Format drift:** Your code expects a single word like `billing`, but the new model replies `"This ticket is about billing."`
- **Bill spikes:** The new model is chattier and writes 5× more words per answer, multiplying your monthly bill.
- **New refusals:** Safety filters change, causing the new model to refuse requests the old one handled fine.

## Example app (Before PreCut)

Throughout this guide, imagine you run a simple Python script called `support_bot.py` that reads incoming customer support tickets and sorts them into categories:

```python
# support_bot.py (your existing code today)
from openai import OpenAI

client = OpenAI()

def classify_ticket(ticket_text, user_id):
    response = client.chat.completions.create(
        model="gpt-4.1-mini",
        messages=[
            {"role": "system", "content": "Classify into: billing, login, bug, feature. One word."},
            {"role": "user", "content": ticket_text},
        ],
    )
    return response.choices[0].message.content.strip()
```

Notice how `"gpt-4.1-mini"` is hard-coded right inside your function. Outputs below come from a sample project; rehearsal and rollout outputs come from stand-in models that mimic a chatty successor and a close alternative so you can see the formats.

## The 7-step roadmap

| step | when to run | where | command or code | what it achieves |
|---|---|---|---|---|
| **1. Know** | Today (takes 10 sec) | Terminal | `precut status` | Finds retiring models in your folder |
| **2. Plan** | When a retirement is < 60d away | Terminal | `precut plan MODEL` | Creates a step-by-step calendar schedule |
| **3. Record** | 1–2 weeks before testing | 1 line in Python | `import precut.record` | Saves real examples locally on your disk |
| **4. Prepare** | Before switching models | Terminal + Python | `precut init` | Moves model names into `precut.json` |
| **5. Rehearse** | Before any user sees the new model | Terminal | `precut run ...` | Tests the new model on your saved examples |
| **6. Switch** | Rollout week | Terminal | `precut rollout ...` | Gradually shifts traffic (1% → 100%) with instant undo |
| **7. Watch** | First 30 days after launch | Terminal | `precut monitor` | Checks for cost jumps or broken answers |

## 1. Know what is retiring

**When:** Run this today on any project folder. · **Where:** Your terminal (inside your project folder).

```bash
precut status --ics retirements.ics
```

```output
  model                        retires     in                 official successor   price  where
  claude-3-7-sonnet-20250219   2026-11-13  RETIRED 32d ago    claude-sonnet-5-5     -33%  summarize.py:1
  gpt-4.1-mini                 2027-01-14  30d                gpt-6-luna            -71%  support_bot.py:8

Checks:
  ! claude-3-7-sonnet-20250219 is listed as retired since 2026-11-13. Calls may already fail or be redirected.
  ! gpt-4.1-mini is an alias: its weights can change without notice. Pin a dated snapshot, e.g. 'gpt-4.1-mini-2025-04-14'.
  ! No precut.json: no central routing table, fallback or rollback switch yet (`precut init`).

Wrote 2 reminder(s) to retirements.ics (alerts 3 days before).
```

PreCut scans your files (`.py`, `.js`, `.ts`, `.yaml`, `.env`, and notebooks) against a catalog of 1,100+ retirement dates and 900+ official successors. Here it found `gpt-4.1-mini` on line 8 of `support_bot.py`, warned that it shuts off in 30 days, and created a `retirements.ics` file you can double-click to add alerts to Apple Calendar, Google Calendar, or Outlook. It also flags:
- aliases that should be pinned to dated snapshots;
- the same model hard-coded across multiple files;
- missing or same-provider fallbacks.

Every token on every line is checked against the catalog, whatever the key or syntax around it (`llm: gpt-4.1-mini`, `bedrock:` blocks, `.env` values, prose in notebooks). Model-shaped names the catalog no longer lists, such as `claude-2.1` or `text-davinci-003`, are listed separately under **Not in catalog, may already be retired**, so a long-retired model never looks like a pass.

> [!NOTE]
> **Why "pinning" matters:** Short names like `gpt-4.1-mini` are floating aliases: providers can silently update them behind the scenes. Dated names like `gpt-4.1-mini-2025-04-14` lock in exact behavior until the shutdown date. Labs also often drop retired models from their own price lists while clouds that resell them keep the dates; PreCut checks every listing of the same model.

In CI, `precut status --fail-within 60` fails the build when a model you use retires within 60 days. `precut calendar --days 30` lists every upcoming retirement; `precut calendar --search NAME` also shows models that have already retired, or says when a name is not in the catalog at all.

## 2. Build a timeline

**When:** As soon as you see a retirement date within 60 days. · **Where:** Your terminal.

```bash
precut plan gpt-4.1-mini --ics plan.ics
```

```output
# Migration plan: gpt-4.1-mini

Retirement: **2027-01-14** (30 days from 2026-12-15)

> **Only 30 days left.** The 60-day plan is compressed to fit; shadow and canary phases are short, so keep the rollback ready.

## 2026-12-15 to 2026-12-22: Baseline and discovery
- [ ] Freeze a golden set from real traffic: `precut golden` (200-500 cases, all request types)
- [ ] Have someone other than the prompt author review it (the .review.md file)
...
```

This gives you a realistic schedule working backward from the shutdown date, covering discovery, prompt remediation, shadow mode, canary ramp, and keeping the old model as a fallback for two weeks, with each phase exported as a calendar event.

## 3. Record real traffic

**When:** At least a few days before you test a new model. · **Where:** Add **1 line** at the very top of your existing Python file.

Instead of inventing fake test cases, let PreCut quietly save a copy of your real requests and the answers your current model gives today:

```python
# support_bot.py
import precut.record          # <-- ADD THIS ONE LINE AT THE TOP (nothing else changes!)
from openai import OpenAI

client = OpenAI()

def classify_ticket(ticket_text, user_id):
    ...
```

Leave your app running normally. Every OpenAI or Anthropic SDK call (sync, async, streaming) is saved locally to `.precut/recordings.jsonl`. (To record only 10% of high-volume traffic, set `PRECUT_SAMPLE=0.1`, or bring your own JSONL/CSV logs.)

> [!IMPORTANT]
> **Your data stays on your machine:** `.precut/` is automatically added to your `.gitignore` so you never accidentally commit customer data to GitHub. PreCut never uploads recordings anywhere.

Once you have ~100–300 recorded calls, pick a clean, balanced test set ("golden set") stratified by request type and input length:

```bash
precut golden --size 200
```

```output
Wrote .precut/golden.jsonl: 120 cases across 4 request type(s), from 240 recorded.
Review: .precut/golden.review.md (someone other than the prompt author), then set approved: true.
```

The review file is meant for someone other than the prompt's author. With `--approved-only`, rehearsals use reviewed cases only.

## 4. Centralize your settings

**When:** Once, before you start testing or switching models. · **Where:** Run `precut init` in your terminal, then update your Python function to read from the config file.

```bash
precut init
```

This creates `precut.json` (with primaries pinned to dated snapshots) plus a weekly GitHub workflow (Mondays 04:00 UTC) that fails on near retirements and drift. Open `precut.json` and give your task a clear route name (like `"ticket-triage"`):

```json
{
  "routes": {
    "ticket-triage": {
      "primary": "gpt-4.1-mini-2025-04-14@openai",
      "fallbacks": ["Qwen/Qwen3-235B-A22B-Instruct-2507@nebius"],
      "candidate": "gpt-6-luna@openai",
      "mode": "off",
      "canary_pct": 0,
      "experiment_id": "triage-2027",
      "prompts": {
        "gpt-6-luna@openai": "prompts/triage_v2.txt"
      },
      "expect": { "type": "label", "values": ["billing", "login", "bug", "feature"] }
    }
  }
}
```

Now update `support_bot.py` to call PreCut's client instead of hard-coding the model name. You will never need to edit Python code again to switch models or roll back:

```python
# support_bot.py (updated to use precut.json)
from precut.runtime import Client

llm = Client("precut.json")

def classify_ticket(ticket_text, user_id):
    reply = llm.chat(
        messages=[
            {"role": "system", "content": "Classify into: billing, login, bug, feature. One word."},
            {"role": "user", "content": ticket_text},
        ],
        user_id=user_id,               # ensures the same user always gets the same model during a rollout
        task="ticket-triage",
        route="ticket-triage",
    )
    return reply.text.strip()
```

| setting in `precut.json` | what it means in plain English |
|---|---|
| `primary` | The model your users get right now (pinned to an exact date). |
| `fallbacks` | Backup model (ideally from a second provider) used automatically if the primary goes down or returns HTTP 404/410 or times out. |
| `candidate` | The new model you want to test and eventually move to. |
| `mode` & `canary_pct` | Controls traffic: `"off"` (0%), `"shadow"` (runs in background), or `"canary"` (serves X% of users via stable SHA-256 user hashing). |
| `prompts` | Optional prompt tweaks tailored specifically for the new model, without altering your old model's prompt. |
| `expect` | Automatic safety check on every live reply (e.g., must be valid JSON, a number, or one of your allowed labels). |

`precut.json` is re-read automatically whenever it changes, so switching, ramping, and rolling back never require a deployment. Call metadata is logged to `.precut/live.jsonl` without prompt or answer text unless `log_text` is enabled.

## 5. Test the new model safely (Rehearsal)

**When:** Before sending a single real user to the new model. · **Where:** Your terminal.

Run your saved requests against the official replacement (`successor`) and any cheaper alternatives you want to compare:

```bash
precut run -m gpt-4.1-mini -c successor -c Qwen/Qwen3-235B-A22B-Instruct-2507@nebius \
  --judge auto --volume 20000
```

```output
Rehearsing 120 real requests of gpt-4.1-mini on 3 target(s), judged by deepseek-ai/DeepSeek-V4-Pro @ Nebius; estimated spend up to $0.08.

  model                                                     verdict  same/close  format  out tok  cost/call  vs today  per month
  gpt-4.1-mini (today's model, re-run)                      -             100%      0%        2  $0.000611       +0%    $366.30
  gpt-6-luna @ OpenAI (official successor)                  risky          58%     42%       27  $0.000164      -73%     $98.26
  Qwen/Qwen3-235B-A22B-Instruct-2507 @ Nebius               review         93%      0%        2  $0.000304      -50%    $182.34

gpt-6-luna @ OpenAI (official successor): RISKY: 58% of cases pass (gate 90%); answers use 10.8x the output tokens
    [format] same label, wrapped in prose | judge 0.60: same value, different format
```

**How to read this result:**
- **`gpt-6-luna` is marked RISKY:** On 42% of tickets, instead of replying `bug`, it wrote full sentences (*"This ticket is about bug."*), which breaks your app's parser and uses 10× more output tokens.
- **How to fix it:** Write a stricter prompt in `prompts/triage_v2.txt` and re-run with `--prompt prompts/triage_v2.txt`. PreCut tests the new prompt on both the new model and your old model so prompt changes and model changes are never confused.
- **Qwen on Nebius** keeps the exact format and halves the monthly cost, with 8 differing cases highlighted in the report for review.

### Sampling by bucket

A day of recorded traffic is mostly the common path, while migrations tend to break in the tail: the longest contexts, the rare tool call, structured output. So the sample is built by bucket rather than by frequency:

- **buckets:** input length quartile (of your own traffic) × uses tools × structured output, so at most 16;
- **per bucket:** sized so a good replacement passes most of the time, not just a perfect one. PreCut assumes a good model is really about 98% right (`--expect-rate 0.98`) and keeps enough cases per bucket for it to clear `--gate` in **every** bucket about 8 runs in 10: around 100 per bucket with 4 buckets at a 90% bar, more with more buckets. (A flat 53 per bucket would let a really-98% model clear all 4 buckets only about 1 time in 4.) A model that is really at 88% still almost never passes. Rare buckets keep all of theirs, and the run says up front how likely a good model is to clear everything, and which buckets are too small to get there. `--per-bucket N` sets the size by hand and `--samples N` caps the total;
- **95% range:** each bucket's pass rate comes with its range (Wilson interval), and a bucket only passes when the **low end** clears the bar. 40/40 could really be about 91%, so it clears 90% but can never clear 95% (that takes about 73/73); 39/40 is 97.5% but could be 87%, so it does not clear 90%. A bucket that passes but is too small to prove it is marked *not proven*, with roughly how many cases would settle it, and keeps the candidate from being marked safe;
- **floor:** a bucket with fewer than `--bucket-floor 5` cases is shown as *too few to judge*;
- **verdict:** each bucket is judged on its own, so 98% on 400 short prompts and 60% on 10 long ones never average out into a green result. The report lists every bucket with its share of recorded traffic, case count, pass rate and worst examples;
- **coverage:** sampling by bucket over-represents rare buckets on purpose, so the report also gives the pass rate **weighted by real traffic**, says how much traffic sits in buckets too small to judge, and how much sits in buckets shown to clear the bar. Many tiny buckets can never make a report look more thorough than it is;
- **comparable runs:** length quartiles move with your traffic, so a bucket could look better only because its definition shifted. Every report (terminal, Markdown, HTML and JSON) records the cutoffs it used and where they came from. `--length-edges last-week.json` reuses them, and the new report says where they came from ("reused from rehearsal-….json: computed from 1,390 recorded requests, 2026-12-09"). Three typed numbers also work (`--length-edges 203,242,258`), but are marked as of unknown origin. Each report also stores a short fingerprint of its cutoffs and origin, so a report whose cutoffs were edited by hand is flagged on reuse instead of passing on its old origin.

```output
gpt-6-luna (stand-in) + strict prompt: RISKY: ... weak bucket(s): length Q4 (> 258 chars) + tools 50% pass (8 cases); 67% of recorded traffic is in 4 bucket(s) that pass but are too small to show they clear 90% ...
    buckets (share of recorded traffic, pass rate with its 95% range):
      length Q1 (<= 203 chars)                      24%    34 cases  100% pass  (89.8%-100%)  not proven, needs ~35 cases
      length Q1 (<= 203 chars) + tools               2%     3 cases  100% pass  (44%-100%)  too few to judge
      length Q2 (204-242 chars)                     25%    35 cases  100% pass  (90.1%-100%)  clears 90%
      length Q4 (> 258 chars) + tools                6%     8 cases   50% pass  (22%-78%)  below 90%
        worst: [format] fields differ: missing order_id; new orderId  case e8c87dac43
    coverage: pass rate weighted by real traffic 97%; 2% of recorded traffic sits in 1 bucket(s) too small to judge, so 98% was judged; 25% of recorded traffic is in buckets shown to clear 90% (95% range)
```

*(From `precut demo`: stand-in models, so the numbers illustrate the method.)*

What each rehearsal feature does:

| part | details |
|---|---|
| comparison | Type-aware: JSON (keys and values), numbers (`8,492,014` = `8492014`; whole numbers such as IDs must match exactly, decimals within 0.5%), labels, text, and tool calls (name and arguments, field by field). Verdicts: `same`, `close`, `changed`, `format`, `refusal`, `error` |
| sampling | By bucket (length quartile × tools × structured output): `--per-bucket` (default sized from `--gate` and `--expect-rate`), a 95% range per bucket, `--bucket-floor 5`, `--samples` to cap the total, `--length-edges` to keep cutoffs fixed across runs |
| noise floor | Today's model is re-run on a sample; candidates are judged against its own baseline variability |
| judge (`--judge auto`) | A model from a different family scores changed answers 0–10 on accuracy, completeness, and format; passes at `0.85` (`--threshold`) |
| checks | `--expect json:order_id,category` (or `number`, `label:a,b`) and `--check file.py:fn` for custom downstream rules |
| gate | `--gate 0.90`: exits with code `2` when no candidate reaches the threshold (for CI) |
| signals & breakdowns | Tracks refusals, format breaks, output-token inflation, tokenizer drift, latency, monthly cost, failures by request type, and pass rate with worst examples per bucket |
| spend guard | Estimates rehearsal API cost upfront and asks before exceeding `--max-spend` ($5 default) |

Run `precut drift --cases .precut/golden.jsonl --approved-only --judge auto` on a schedule (included in the weekly GitHub workflow from `precut init`) to catch silent weight changes behind a pinned model. For rubric-heavy evaluation, `precut export` writes a [promptfoo](https://www.promptfoo.dev) config from the same cases.

## 6. Switch gradually (with instant undo)

**When:** Once your rehearsal passes. · **Where:** Your terminal (no code edits or redeploys needed).

**Step A: Shadow mode (0% user impact):** Both models run on live tickets, but users still only see the old model's answer while PreCut compares them in the background:

```bash
precut rollout shadow --route ticket-triage
precut rollout status --route ticket-triage
```

**Step B: Canary ramp (1% → 5% → 20% → 50% → 100%):** Start sending 1% of real users to the new model, then step up once health checks pass:

```bash
precut rollout start --route ticket-triage      # starts at 1% of users
precut rollout advance --route ticket-triage    # moves to 5%, then 20%, 50%, 100% when safe
```

```output
route ticket-triage: mode canary, canary 20%, 4.0h in this stage
  control     336 calls  failures 0.0%  refusals 0.0%  contract 0.0%  tokens out 2
  canary       64 calls  failures 0.0%  refusals 0.0%  contract 0.0%  tokens out 3

Decision: HOLD: 20.0 more hour(s) at 20% before advancing
  watch: canary uses 3.0x the output tokens (cost and rate limits)
```

Stage minimums and maximum allowed failure-rate regression (canary minus control):

| stage | minimum duration | max regression |
|---|---|---|
| 1% | 2 hours | 5% |
| 5% | 6 hours | 3% |
| 20% | 24 hours | 2% |
| 50% | 48 hours | 2% |
| 100% | - | - |

- `precut rollout advance` refuses to move on until the stage is old enough and healthy.
- `precut rollout status` exits with `1` when a limit is crossed, so a scheduler can trigger automatic rollback.

**Step C: Instant undo (if anything looks wrong):** Because `support_bot.py` re-reads `precut.json` automatically, rolling back takes one second and zero deployments:

```bash
precut rollout rollback --route ticket-triage   # immediately sets canary traffic back to 0%
```

When you reach 100% and everything is stable, run `precut rollout finish --route ticket-triage` to promote the new model to primary while keeping the old model as fallback #1 for two weeks until its shutdown date.

## 7. Watch the first 30 days

**When:** Once a week during the month after switching. · **Where:** Your terminal.

```bash
precut monitor --days 30
```

```output
Last 30 days:
  gpt-4.1-mini-2025-04-14@openai: 536 calls, refusals 0.0%, contract failures 0.0%, errors 0.0%, fallbacks 0.0%, 2 tokens out per call
  gpt-6-luna@openai: 4,820 calls, refusals 0.0%, contract failures 0.0%, errors 0.0%, fallbacks 0.0%, 3 tokens out per call
```

This confirms your new model is staying concise, honoring your output rules, and not hitting silent fallbacks.

## Best-practice checklist

How PreCut maps to industry migration guides. **yes**: automated · **partly**: PreCut provides the tooling, you review the output · **no**: handled in your own dashboards.

**[LLM API Versioning and Model Migration](https://alivedise.github.io/backend-engineering-essentials/ai-backend-patterns/llm-api-versioning-and-model-migration)**

| practice | covered | how PreCut handles it |
|---|---|---|
| Pin production to dated snapshots | yes | `status` flags aliases and names the snapshot; `init` pins primaries; runtime warns on aliases |
| Centralize model IDs, with primary and fallback | yes | `precut.json` routing table; `status` flags IDs hard-coded across multiple files |
| Track retirement dates & reminders | yes | Catalog across all hosts, `status --ics`, `plan --ics`, `--fail-within` in CI |
| Golden dataset from production traffic (200–500 cases) | yes | `precut.record` + `precut golden` (stratified by request type) |
| Reference outputs from a validated run | partly | Recordings capture today's answers; a teammate reviews `.review.md` and sets `approved: true` |
| LLM judge from a different model family | yes | `--judge auto`, `--threshold 0.85` |
| Scheduled drift runs & CI gate at 0.90 | yes | `precut drift`, `--gate 0.90`, weekly GitHub workflow created by `init` |
| Canary ramp with stable user bucketing | yes | Deterministic user hashing in runtime + `rollout start/advance/status` |
| Zero-deploy rollback | yes | `precut rollout rollback` hot-reloads `precut.json` on the next request |
| Provider-diverse fallback chain | yes | Runtime `Client` automatically fails over on HTTP 404/410 or timeouts |
| Version prompts per model | yes | `prompts` map in `precut.json`; isolated testing with `run --prompt` |

**[Model Deprecation Is a Systems Migration](https://tianpan.co/blog/2026/04/20/model-deprecation-systems-migration)**

| issue or practice | covered | how PreCut handles it |
|---|---|---|
| Behavior changes & token blowups | yes | Changed/format verdicts, output-token multiplier, projected monthly spend |
| Output schema drift & silent parser breaks | yes | Type-aware comparison, `--expect` contracts, live contract checks |
| Refusal-rate changes at scale | yes | Refusal verdicts broken down by request type in rehearsals, canary, and monitor |
| Tokenizer drift | yes | Input token counts compared side-by-side against today's model |
| Context rot on long inputs | partly | Failures broken down by input length |
| Prompt incompatibility | yes | `--prompt` isolation and per-model prompts in `precut.json` |
| Invisible downstream effects | partly | `--check file.py:fn` runs your custom validation code on every answer |
| Keep old endpoint as fallback for 2 weeks | yes | `rollout finish` automatically keeps the retiring model as fallback #1 |
| Downstream business metrics (revenue, churn) | no | Not visible to PreCut; watch those in your own analytics |

## All commands

Run `precut help` for this list in your terminal, and `precut help COMMAND` for the options of one command.

| command | what it does |
|---|---|
| **Try it** | |
| `precut demo` | record and rehearse on stand-in models: no API key, no cost |
| **Know what retires** | |
| `precut status [PATH] [--fail-within 60] [--ics FILE]` | models in your code: retirements, successors, unknown names, pinning |
| `precut calendar [--days 90] [--search NAME] [--hosts openai anthropic]` | upcoming retirements; a name search also shows models already retired |
| `precut plan MODEL [--ics FILE]` | a dated migration plan working back from the shut-off date |
| **Record and prepare** | |
| `precut init [PATH]` | create precut.json (one routing table) and a weekly CI check |
| `precut golden [--size 300]` | turn recordings into a balanced test set for someone to review |
| **Rehearse** | |
| `precut run -m MODEL -c successor -c MODEL@HOST [--judge auto] [--prompt FILE]` | replay real requests on candidates: verdicts by bucket, cost per month |
| `precut drift -m MODEL --cases golden.jsonl [--gate 0.90]` | today's model against its own reference answers (CI) |
| `precut export -m MODEL -c successor --out promptfooconfig.yaml` | write a promptfoo config from your recorded requests |
| **Switch** | |
| `precut rollout ACTION [--route NAME]` | ACTION: shadow, start, status, advance, rollback or finish |
| `precut swap OLD NEW[@host] [PATH] [--write]` | change a model name across code that names it directly |
| `precut monitor [--days 30]` | after the switch: refusals, contract failures, tokens, latency |
| **Maintenance** | |
| `precut update` | refresh the model catalog (otherwise refreshed once a day) |
| `precut site OUTDIR` | build the single-file demo page |
| `precut help [COMMAND]` | this list, or the options of one command |

Recording is one line in your app, not a command: `import precut.record`.

## Python API

Prefer driving PreCut directly from a Python script instead of the command line? Every CLI command has a Python equivalent:

```python
import precut as rh

m = rh.find("gpt-4.1-mini")
print(m.retires, rh.successor_of(m).api_id)            # 2027-01-14 gpt-6-luna

from precut.harness import stratified
cases = stratified(rh.load_cases(".precut/golden.jsonl", approved_only=True), per_bucket=100)
res = rh.rehearse(cases, m, [rh.resolve("successor", m),
                             rh.resolve("Qwen/Qwen3-235B-A22B-Instruct-2507@nebius", m)])
for r in res["candidates"]:
    print(r.target.label, r.pass_rate, rh.verdict(r, res["noise"]))
```

## Settings & keys

| environment variable | what it controls |
|---|---|
| `OPENAI_API_KEY`, `ANTHROPIC_API_KEY`, `NEBIUS_API_KEY`, `OPENROUTER_API_KEY`, … | Your existing provider API keys (PreCut reads them automatically) |
| `PRECUT_BASE_URL_<HOST>` | Point a provider to a custom proxy, gateway, or Azure endpoint |
| `PRECUT_DIR`, `PRECUT_SAMPLE`, `PRECUT_MAX`, `PRECUT_OFF` | Change folder location, sampling rate (e.g. `0.1` = 10%), max recordings, or disable recording |
| `PRECUT_PRICES`, `PRECUT_OFFLINE` | Use a local model catalog file without touching the internet |

Supported hosts: OpenAI, Anthropic, Google, Nebius, OpenRouter, Together, Fireworks, Groq, DeepInfra, Cerebras, SambaNova, Novita, Hyperbolic, Mistral, xAI, DeepSeek.

## Limits

- Retirement dates and successors come from LiteLLM's community-maintained catalog: usually accurate, not an official SLA. Always confirm critical cut-off dates with your provider.
- Automated checks and LLM judges catch formatting and content regressions, but a human should still skim the changed examples before launching.
- The runtime client supports standard chat completions; streaming and image inputs are not supported yet. Rehearsals compare tool calls from non-streaming responses; tool calls inside recorded streams are not captured yet.
- `precut demo` uses stand-in models: its numbers show how the method works, not how any real model behaves.

MIT license.
