# Changelog

## 0.1.12 (2026-12-25)
- **Buckets are sized so a good model passes most of the time.** 0.1.11 kept enough cases for a perfect bucket to clear the bar with one miss (53 at 90%), but a model that is really 98% right then clears a bucket of 53 only about 71% of the time, and all 4 buckets about 1 time in 4. Buckets are now sized so a model at `--expect-rate` (default 0.98) clears every bucket about 8 runs in 10: around 100 per bucket for 4 buckets at a 90% bar, more with more buckets. A model that is really at 88% still almost never passes. Thanks again to the r/LLMDevs thread.
- **The run says up front how likely a good model is to pass.** Before rehearsing, PreCut prints the chance that a model at `--expect-rate` clears every bucket with the sample it actually drew, and names the buckets too small to get there (and whether that is because few requests were recorded or because `--samples` caps the total).
- **`--samples` no longer caps the total at 300 by default.** The per-bucket size decides; `--samples N` still sets a cap. `--expect-rate` must be above `--gate`.

## 0.1.11 (2026-12-25)
- **Buckets are judged on their 95% range, not their raw pass rate.** Each bucket now shows its pass rate with a range (Wilson interval), and only passes when the low end clears the bar. 40/40 could really be about 91%, so it clears a 90% bar but can never clear 95% (that takes about 73/73); 39/40 is 97.5% but could be 87%, so it no longer passes a 90% bar. A bucket that passes but is too small to prove it is marked *not proven*, with roughly how many cases would settle it, and the candidate is marked review instead of safe. Thanks to the r/LLMDevs thread.
- **Sample size follows the bar.** `--per-bucket` now defaults to enough cases for a bucket to clear `--gate` with one miss (53 at 0.90, 110 at 0.95) instead of a flat 40. `--per-bucket N` still sets it by hand.
- **Coverage shows proven traffic.** The coverage line, and the JSON report, add the share of recorded traffic in buckets shown to clear the bar. Bucket tables in the terminal, Markdown and HTML reports gain a range column and a status (clears, below, not proven, too few to judge).

## 0.1.10 (2026-12-16)
- **Animated demo.** A 20-second terminal recording (`docs/demo.gif`, real output of `precut status` and `precut demo`) now sits at the top of the README and the PyPI page.
- **Step-by-step video.** An 80-second walkthrough of the seven migration steps (`docs/precut-steps.mp4`, real command output on a small support bot) opens the demo page's Get started tab and is linked from the README.
- **`precut status` fits a normal terminal.** Its table columns are sized to their content instead of fixed 34-character columns, so a typical result is under 100 characters wide instead of 142.
- **Quiet when piped.** Piping output into `head` or similar no longer prints a `BrokenPipeError`.

## 0.1.9 (2026-12-16)
- **Reused cutoffs are verified.** Each JSON report now stores a short fingerprint of its length cutoffs, their origin and its date (`length_edges_fingerprint`). When a report is reused with `--length-edges`, PreCut recomputes it: if a cutoff was edited by hand after the report was saved, it warns and records the cutoffs as "EDITED after it was saved, origin unknown" instead of repeating the old sample size. Reports saved before 0.1.9 are reused as "not verified". The fingerprint catches hand edits, it is not a security seal. Thanks to the r/LLMDevs thread.
- **One-command releases.** Pushing a version tag (`git tag v0.1.9` then `git push origin v0.1.9`) now publishes everything: the workflow checks the tag matches `pyproject.toml`, uploads to PyPI, then creates the GitHub release with that version's changelog section as notes.

## 0.1.8 (2026-12-16)
- **Get started ends with `precut help`**: the demo page's first tab now shows the command and its exact console output, generated from the same list.

## 0.1.7 (2026-12-16)
- **`precut help`** lists every command, grouped by step, with an example and a one-line description; `precut help COMMAND` shows the options of one command. Running `precut` with no arguments shows the same list, and every option now has a description.
- **"All commands" section** in the docs and README, generated from the same list as `precut help`, so the two cannot drift apart.
- **Docs tab fits phones.** The Docs tab of the demo page was wider than a phone screen (the sidebar and text spread to about 900 pixels); its column now stays at screen width, with wide tables and code scrolling inside their own boxes.
- **Cutoff provenance travels with reuse.** `--length-edges last-week.json` now records where the cutoffs came from in the new report ("reused from rehearsal-….json: computed from 1,390 recorded requests, 2026-12-09"); three typed numbers are marked "typed by hand, origin unknown". Reports suggest passing their own JSON file, print the exact command to compare a later run, and store `ran_at` in the JSON. Thanks to the r/LLMDevs thread.

## 0.1.6 (2026-12-16)
- **Sample report refreshed.** The demo page's "Sample report" tab now shows a report produced by `precut demo`, with bucket tables, shares of traffic, the coverage line, length cutoffs and the worst example per bucket. `precut demo` reproduces it exactly.
- **Report headers readable in Markdown.** The model, request count and cutoff lines of saved `.md` reports were merged into one paragraph when rendered (on GitHub, for example); each is now its own line.
- **Clearer request-type names.** Words containing digits are dropped whole, so "Extract the 7-digit order number" is grouped as "extract the order number" instead of "extract the -digit order".

## 0.1.5 (2026-12-16)
- **Comparable runs over time.** Length quartiles are computed from your traffic, so they move as it changes, and a bucket could look better only because its definition shifted. Every report now records the cutoffs it used and where they came from: in the terminal output, the Markdown and HTML reports, and the JSON report (`length_edges`, `length_edges_source`).
- **`--length-edges`** keeps the cutoffs fixed: give three numbers (`--length-edges 203,242,258`) or a previous JSON report, and the new run uses the same bucket definitions. Thanks again to the r/LLMDevs thread.

## 0.1.4 (2026-12-16)
- **Coverage of unjudged traffic.** Every bucket now shows its share of *recorded* traffic (counted before sampling), and each report says how much traffic sits in buckets too small to judge, for example "2% of recorded traffic sits in 1 bucket too small to judge, so 98% was judged". Many tiny buckets can no longer make a report look more thorough than it is. Thanks to the r/LLMDevs thread for the idea.
- **Pass rate weighted by real traffic.** Sampling by bucket deliberately over-represents rare buckets, so the sample's raw pass rate is not what users would see. Reports now also give the pass rate weighted by each judged bucket's share of recorded traffic. The JSON report adds a `coverage` block per candidate.
- **Readable field differences.** "fields differ" notes now name the fields (`missing order_id; new orderId`) instead of full paths, so the worst example per bucket is no longer cut off.
- **Fix:** `precut site` failed with a SyntaxError on Python 3.9 to 3.11. It now works on every supported version, and has a test.

## 0.1.3 (2026-12-16)
- **Windows fix:** saving a rehearsal report (and `precut demo`) crashed on Windows with `UnicodeEncodeError: 'charmap' codec can't encode character '\u2192'`. Windows defaults to the cp1252 text encoding, which cannot store some characters in the report. Every file PreCut reads or writes (reports, recordings, golden sets, configs, the catalog, the site) now uses UTF-8 explicitly, and console output never crashes on a character the terminal cannot show.
- CI now fails on any file access that relies on the system's default encoding, so this class of Windows-only bug is caught before release.

## 0.1.2 (2026-12-16)

Thanks to everyone who tried 0.1.1 and sent feedback. Most of this release comes from it.

### Fewer false all-clears
- **Any key, any syntax.** `precut status` and the web checker now check every token on every line against the catalog, so models under keys like `llm:` or `bedrock:`, in `.env` values or in notebook prose are found. Before, only `model=`-style keys and quoted strings were matched.
- **"Not in catalog, may already be retired".** Model-shaped names the catalog no longer lists (for example `claude-2.1`, `text-davinci-003`, `gpt-3.5-turbo-0301`) are now listed separately instead of silently skipped.
- **Retired models in calendar searches.** `precut calendar --search NAME` and the web calendar now show models that have already retired (in red, with their successor), and say plainly when a name is not in the catalog at all, instead of "nothing retires in that window".

### Rehearsals that look at the tail, not just the average
- **Sampling by bucket.** Cases are grouped by input length quartile × tool use × structured output (at most 16 buckets). Each bucket keeps up to `--per-bucket 40` cases, and rare buckets keep all of theirs, so the long, tool-calling and structured requests are not crowded out by the common path.
- **Per-bucket verdicts.** Each bucket is judged on its own: a weak bucket blocks a "safe" verdict even when the overall pass rate looks fine, and a very weak one (25 points under the bar) makes it "risky".
- **Bucket floor.** A bucket with fewer than `--bucket-floor 5` cases is marked "too few to judge" and cannot pass silently.
- **Bucket tables and worst examples** in the text, Markdown and HTML reports. The JSON report now has `{"models": [...], "buckets": {...}}`.
- **Tool calls are compared.** Recorded and replayed tool calls (OpenAI `tool_calls`, Anthropic `tool_use`) are stored as structured JSON and compared by name and arguments, field by field. Before, a response that only called a tool was recorded as an empty answer.

### Fixes
- **Whole numbers must match exactly.** Numbers were compared with a 0.5% tolerance, so order numbers or IDs like `8492014` and `8492015` counted as the same. Whole numbers now need an exact match; decimals keep the tolerance for rounding.
- **Packaging metadata.** The license is now declared in the current format (`license = "MIT"`, `license-files`). The old format stops building on 2027-02-18.

### New
- **`precut demo`** runs the whole record-and-rehearse loop on stand-in models served on your machine: no API key, no cost, no calls to any provider. It shows the buckets at work (a strict prompt fixes the common path, while the long tool-call bucket still fails). The test-drive notebook has a new step 0 that runs it.

### Website and docs
- Hero tabs wrap onto two lines on phones instead of scrolling sideways; copy buttons are larger on small screens.
- Docs: no-key demo, any-key scanning, "not in catalog", sampling by bucket, tool-call and whole-number comparison.
- CI tests Python 3.10, 3.12 and 3.13 (GitHub's runners no longer offer 3.9; PreCut still supports it), with updated GitHub actions, and runs every version even when one fails (`fail-fast: false`).

## 0.1.1 (2026-12-15)
- `precut status` no longer walks dependency, environment or hidden folders (`node_modules`, Anaconda, venvs, `AppData`), skips lock files, and stops with a clear message on folders with more than 20,000 code files, such as a home folder. Catalog lookups are indexed.

## 0.1.0 (2026-12-15)
- First release.
