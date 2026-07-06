# NOFO Analyzer

Turn a 50-page federal grant notice into a one-page **go/no-go brief** in under a minute.

Grant teams lose hours triaging Notices of Funding Opportunity (NOFOs) — hunting through dense PDFs for the four things that actually decide whether to pursue: *Are we eligible? Can we hit the match? When is it due? How is it scored?* This tool reads the notice and extracts exactly those decision-critical facts into a clean, skimmable Markdown brief, plus a set of sharp go/no-go questions to put to the client.

Built by **GreyMora** as part of a funding & financing toolkit for small organizations.

---

## What it pulls

- Program, agency, opportunity/assistance-listing number
- **Key dates** — application deadline (with time + timezone), any LOI/pre-app stage, award/start
- **Funding** — award floor/ceiling, expected number of awards, total pool, project period
- **Cost share / match** — the requirement that silently disqualifies more applicants than anything else
- **Eligibility** + geographic/rural/tribal restrictions
- **Required attachments & registrations** (SAM.gov, UEI, SF-424 family, letters, certifications)
- **Scoring criteria** with point weights
- **Red flags** — what would disqualify or sink a typical small nonprofit
- **Go/no-go questions** — what to ask the client before committing to write

## Install

```bash
pip install -r requirements.txt        # anthropic; pypdf + requests optional
export ANTHROPIC_API_KEY=sk-ant-...
```

Plain-text input needs only `anthropic`. Add `pypdf` for PDF input, `requests` for URL input.

## Use

```bash
# From a downloaded PDF
python nofo_analyzer.py path/to/nofo.pdf

# From a URL
python nofo_analyzer.py https://agency.gov/nofo.html

# From piped text
cat nofo.txt | python nofo_analyzer.py -

# Raw JSON instead of the brief (for piping into other tools)
python nofo_analyzer.py nofo.pdf --json > brief.json

# Cheaper/faster model for bulk triage
python nofo_analyzer.py nofo.pdf --model claude-haiku-4-5-20251001
```

## Example

Input: [`samples/sample-nofo-usda-dlt.txt`](samples/sample-nofo-usda-dlt.txt) — an illustrative excerpt reflecting the USDA Distance Learning & Telemedicine program (Assistance Listing 10.855).

Output: [`samples/sample-brief-usda-dlt.md`](samples/sample-brief-usda-dlt.md) — the one-page brief the tool produces.

```bash
python nofo_analyzer.py samples/sample-nofo-usda-dlt.txt
```

## How it works

The extraction contract lives in one place (`EXTRACTION_SCHEMA` in `nofo_analyzer.py`) so the prompt and the rendered brief never drift. The model is instructed to return strict JSON, to write *"Not specified in notice"* rather than invent any figure, and to preserve deadline times and timezones verbatim. The renderer tolerates the model returning a field as a list, a dict, or a text blob, so the brief stays clean even when a notice is messy.

## Limits & honesty

- **Always verify against the source notice.** This is a triage accelerator, not a compliance document. Dates and dollar figures must be confirmed against the live NOFO before anyone relies on them — the brief says so on every page.
- Very long notices are truncated to the first ~180k characters (the decision-critical sections are almost always up front); for unusual notices, spot-check.
- The sample figures track a recent DLT cycle and are for demonstration; the live program terms change each cycle.

## Roadmap

- Batch mode: point it at a folder of NOFOs, get a ranked triage table
- Fit scoring against a client profile (auto go/no-go recommendation)
- Deadline export to calendar / task tracker
