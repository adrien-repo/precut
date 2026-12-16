# Changelog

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
