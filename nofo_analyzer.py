#!/usr/bin/env python3
"""
NOFO Analyzer — turn a dense grant notice into a one-page go/no-go brief.

Feed it a Notice of Funding Opportunity (NOFO/NOFA/RFP) as a local file
(.txt or .pdf), a URL, or piped stdin. It extracts the decision-critical
facts — eligibility, deadlines, award size, match requirements, required
attachments, and scoring criteria — into a clean Markdown brief a grant
team can triage in 60 seconds instead of 60 minutes.

Usage:
    python nofo_analyzer.py path/to/nofo.pdf
    python nofo_analyzer.py https://example.gov/nofo.html
    cat nofo.txt | python nofo_analyzer.py -
    python nofo_analyzer.py nofo.pdf --json > brief.json
    python nofo_analyzer.py nofo.pdf --model claude-haiku-4-5-20251001

Requires: ANTHROPIC_API_KEY in the environment.
Optional deps: pypdf (PDF input), requests (URL input). Plain-text works with neither.

Built by GreyMora. Part of the funding & financing toolkit.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

MODEL_DEFAULT = "claude-sonnet-5"

# The extraction contract. Everything the tool promises to pull lives here so the
# prompt and the output stay in lockstep. Order = reading order of the final brief.
EXTRACTION_SCHEMA = {
    "program_name": "Official program / opportunity title",
    "agency": "Funding agency and any sub-agency/office",
    "opportunity_number": "The CFDA/Assistance Listing or opportunity number, if present",
    "summary": "2-3 sentence plain-English description of what this funds and why",
    "key_dates": {
        "posted": "Date posted, if given",
        "loi_due": "Letter of Intent / pre-application due date, if any",
        "application_due": "Full application deadline (date AND time AND timezone if stated)",
        "award_notice": "Anticipated award / project start date, if given",
    },
    "funding": {
        "total_program_funding": "Total pool available",
        "award_ceiling": "Max per award",
        "award_floor": "Min per award",
        "expected_awards": "Number of awards expected",
        "project_period": "Length of the grant / period of performance",
    },
    "cost_share": "Match / cost-share requirement — percentage and whether cash or in-kind. State 'None' if none.",
    "eligibility": "Exactly who may apply (org types), stated verbatim-close. Flag anything narrow.",
    "geographic_restrictions": "Any state/region/rural/tribal/service-area limits. 'None' if none.",
    "required_attachments": "Bulleted list of every required form, attachment, or registration (SAM.gov, budget, letters, etc.)",
    "scoring_criteria": "Review criteria and their point weights, if published (e.g., Need 25 pts, Approach 30 pts...)",
    "red_flags": "Anything that would disqualify or seriously complicate a typical small nonprofit — short deadline, heavy match, incumbent advantage, registration lead time, unusual eligibility.",
    "fit_questions": "3-5 sharp questions a grant writer should ask the client to decide go/no-go on THIS opportunity.",
}

SYSTEM_PROMPT = """You are a senior grant strategist. You read dense federal and \
foundation funding notices and extract exactly the facts that decide whether an \
organization should pursue the opportunity. You are precise, you never invent \
figures, and when a fact is not stated in the source you write "Not specified in \
notice" rather than guessing. Dates must include time and timezone when the source \
gives them. You write for a busy nonprofit director who has 60 seconds."""


def build_user_prompt(nofo_text: str) -> str:
    schema_json = json.dumps(EXTRACTION_SCHEMA, indent=2)
    return f"""Extract the following fields from the funding notice below. Return \
ONLY a single JSON object matching this schema exactly (same keys, nested where \
shown). For any field not stated in the notice, use the string "Not specified in \
notice". Do not add keys. Do not include commentary outside the JSON.

SCHEMA:
{schema_json}

FUNDING NOTICE:
\"\"\"
{nofo_text}
\"\"\"
"""


def read_source(source: str) -> str:
    """Load NOFO text from stdin ('-'), a URL, a .pdf, or a text file."""
    if source == "-":
        return sys.stdin.read()

    if source.startswith(("http://", "https://")):
        try:
            import requests
        except ImportError:
            sys.exit("URL input needs 'requests'. Install it or download the file first.")
        resp = requests.get(source, timeout=30, headers={"User-Agent": "NOFO-Analyzer"})
        resp.raise_for_status()
        # If it's a PDF served over HTTP, hand the bytes to the PDF path.
        if source.lower().endswith(".pdf") or "application/pdf" in resp.headers.get("content-type", ""):
            return _pdf_bytes_to_text(resp.content)
        return _strip_html(resp.text)

    path = Path(source)
    if not path.exists():
        sys.exit(f"File not found: {source}")
    if path.suffix.lower() == ".pdf":
        return _pdf_bytes_to_text(path.read_bytes())
    return path.read_text(encoding="utf-8", errors="ignore")


def _pdf_bytes_to_text(data: bytes) -> str:
    try:
        from pypdf import PdfReader
    except ImportError:
        sys.exit("PDF input needs 'pypdf' (pip install pypdf), or convert to .txt first.")
    import io

    reader = PdfReader(io.BytesIO(data))
    return "\n".join(page.extract_text() or "" for page in reader.pages)


def _strip_html(html: str) -> str:
    """Cheap tag strip so URL/HTML input stays dependency-light."""
    import re

    text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ", html, flags=re.DOTALL | re.IGNORECASE)
    text = re.sub(r"<[^>]+>", " ", text)
    text = re.sub(r"&nbsp;", " ", text)
    text = re.sub(r"[ \t]+", " ", text)
    text = re.sub(r"\n\s*\n\s*\n+", "\n\n", text)
    return text.strip()


def analyze(nofo_text: str, model: str) -> dict:
    try:
        from anthropic import Anthropic
    except ImportError:
        sys.exit("Missing dependency: pip install anthropic")

    if not os.environ.get("ANTHROPIC_API_KEY"):
        sys.exit("Set ANTHROPIC_API_KEY in your environment.")

    # Guard the context window on very long notices; the decision-critical facts
    # (eligibility, dates, award, criteria) are almost always in the first pages.
    if len(nofo_text) > 180_000:
        nofo_text = nofo_text[:180_000]

    client = Anthropic()
    resp = client.messages.create(
        model=model,
        max_tokens=2000,
        system=SYSTEM_PROMPT,
        messages=[{"role": "user", "content": build_user_prompt(nofo_text)}],
    )
    raw = resp.content[0].text.strip()
    # Model is asked for pure JSON; tolerate a ```json fence just in case.
    if raw.startswith("```"):
        raw = raw.split("```", 2)[1].lstrip("json").strip()
    return json.loads(raw)


def to_markdown(d: dict) -> str:
    def g(*keys, default="Not specified in notice"):
        cur = d
        for k in keys:
            if not isinstance(cur, dict):
                return default
            cur = cur.get(k, default)
        return cur or default

    dates = d.get("key_dates", {}) if isinstance(d.get("key_dates"), dict) else {}
    fund = d.get("funding", {}) if isinstance(d.get("funding"), dict) else {}

    lines = [
        f"# NOFO Brief — {g('program_name')}",
        "",
        f"**Agency:** {g('agency')}  ",
        f"**Opportunity #:** {g('opportunity_number')}",
        "",
        f"> {g('summary')}",
        "",
        "## ⏱ Key Dates",
        f"- **Application due:** {dates.get('application_due', 'Not specified in notice')}",
        f"- **LOI / pre-app due:** {dates.get('loi_due', 'Not specified in notice')}",
        f"- **Posted:** {dates.get('posted', 'Not specified in notice')}",
        f"- **Award / start:** {dates.get('award_notice', 'Not specified in notice')}",
        "",
        "## 💰 Funding",
        f"- **Award ceiling:** {fund.get('award_ceiling', 'Not specified in notice')}",
        f"- **Award floor:** {fund.get('award_floor', 'Not specified in notice')}",
        f"- **Expected awards:** {fund.get('expected_awards', 'Not specified in notice')}",
        f"- **Total program funding:** {fund.get('total_program_funding', 'Not specified in notice')}",
        f"- **Project period:** {fund.get('project_period', 'Not specified in notice')}",
        f"- **Cost share / match:** {g('cost_share')}",
        "",
        "## ✅ Eligibility",
        f"{g('eligibility')}",
        "",
        f"**Geographic limits:** {g('geographic_restrictions')}",
        "",
        "## 📎 Required Attachments",
        _bullets(d.get("required_attachments")),
        "",
        "## 🎯 Scoring Criteria",
        _bullets(d.get("scoring_criteria")),
        "",
        "## 🚩 Red Flags",
        _bullets(d.get("red_flags")),
        "",
        "## ❓ Go / No-Go Questions for the Client",
        _bullets(d.get("fit_questions")),
        "",
        "---",
        "*Generated by the GreyMora NOFO Analyzer. Verify all dates and figures against the source notice before relying on them.*",
    ]
    return "\n".join(lines)


def _bullets(value) -> str:
    """Render a field that may come back as a list, a newline blob, or a string."""
    if value is None:
        return "- Not specified in notice"
    if isinstance(value, list):
        return "\n".join(f"- {item}" for item in value) or "- Not specified in notice"
    if isinstance(value, dict):
        return "\n".join(f"- **{k}:** {v}" for k, v in value.items())
    text = str(value).strip()
    if "\n" in text:
        return "\n".join(f"- {ln.strip('-• ').strip()}" for ln in text.splitlines() if ln.strip())
    return f"- {text}"


def main() -> None:
    ap = argparse.ArgumentParser(description="Turn a NOFO into a one-page go/no-go brief.")
    ap.add_argument("source", help="Path to .txt/.pdf, a URL, or '-' for stdin")
    ap.add_argument("--model", default=MODEL_DEFAULT, help=f"Anthropic model (default: {MODEL_DEFAULT})")
    ap.add_argument("--json", action="store_true", help="Emit raw JSON instead of the Markdown brief")
    args = ap.parse_args()

    nofo_text = read_source(args.source).strip()
    if len(nofo_text) < 200:
        sys.exit("Source text looks too short to be a NOFO — check the input.")

    data = analyze(nofo_text, args.model)
    print(json.dumps(data, indent=2) if args.json else to_markdown(data))


if __name__ == "__main__":
    main()
