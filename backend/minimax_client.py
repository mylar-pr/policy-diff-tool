"""Thin wrapper around MiniMax's OpenAI-compatible chat completions API,
used to explain structural policy-document changes in plain language."""
import json
import os
import re

from openai import OpenAI

# MiniMax M2.x models always emit a <think>...</think> block and it cannot be
# disabled (per MiniMax docs); strip it before parsing the response.
_THINK_RE = re.compile(r"<think>.*?</think>\s*", re.DOTALL)


def _strip_thinking(text: str) -> str:
    return _THINK_RE.sub("", text or "").strip()


MINIMAX_BASE_URL = os.environ.get("MINIMAX_BASE_URL", "https://api.minimax.io/v1")
MINIMAX_MODEL = os.environ.get("MINIMAX_MODEL", "MiniMax-M2.7")

SYSTEM_PROMPT = """You are a healthcare policy analyst. You are given pairs of \
sections from two versions of the same insurance/health plan policy document \
(v1 = old, v2 = new), each already identified as added, removed, or modified. \
For each one, explain in plain language what changed and why it matters to the \
people affected (patients, providers, and/or the payer/health plan).

Rules:
- Ground every claim in the actual section text given. Never invent details.
- Classify each change into one of: "new_exclusion", "coverage_limit_change", \
"prior_auth_change", "added_coverage", "removed_coverage", "wording_clarification", \
"other".
- Keep summaries concise: 1-2 sentences for "summary", 1-2 sentences for \
"why_it_matters" that names who is affected and how (e.g. "Patients now need to \
get MRI scans pre-approved, which can delay imaging by several days").
- Respond with ONLY a JSON array, no prose before or after, matching this shape:
[{"change_index": 0, "change_type": "...", "summary": "...", "why_it_matters": "..."}, ...]
- Include exactly one object per change given, in the same order, using the given \
change_index values.
"""


def _client() -> OpenAI:
    api_key = os.environ.get("MINIMAX_API_KEY")
    if not api_key:
        raise RuntimeError("MINIMAX_API_KEY is not set (check your .env file)")
    return OpenAI(api_key=api_key, base_url=MINIMAX_BASE_URL)


def _build_changes_block(changes: list) -> str:
    parts = []
    for idx, c in enumerate(changes):
        parts.append(f"### Change {idx} — status: {c['status']}, title: {c['title']}")
        if c["status"] == "removed":
            parts.append(f"v1 text (removed in v2):\n```\n{c['v1_text']}\n```")
        elif c["status"] == "added":
            parts.append(f"v2 text (new in v2):\n```\n{c['v2_text']}\n```")
        else:
            parts.append(f"v1 text:\n```\n{c['v1_text']}\n```\n\nv2 text:\n```\n{c['v2_text']}\n```")
    return "\n\n".join(parts)


def _extract_json_array(text: str):
    text = text.strip()
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass
    start, end = text.find("["), text.rfind("]")
    if start != -1 and end != -1 and end > start:
        try:
            return json.loads(text[start:end + 1])
        except json.JSONDecodeError:
            pass
    return None


def explain_changes(changes: list) -> list:
    """Given a list of non-unchanged section changes, return the same list with
    'change_type', 'summary', and 'why_it_matters' filled in via a single LLM call."""
    if not changes:
        return []

    client = _client()
    messages = [
        {"role": "system", "content": SYSTEM_PROMPT},
        {
            "role": "user",
            "content": (
                f"Here are {len(changes)} section changes between policy v1 and v2:\n\n"
                f"{_build_changes_block(changes)}\n\n"
                "Return the JSON array now."
            ),
        },
    ]

    response = client.chat.completions.create(
        model=MINIMAX_MODEL,
        messages=messages,
        temperature=0.2,
    )
    raw = _strip_thinking(response.choices[0].message.content)
    parsed = _extract_json_array(raw)

    by_index = {}
    if parsed:
        for item in parsed:
            idx = item.get("change_index")
            if isinstance(idx, int):
                by_index[idx] = item

    results = []
    for idx, c in enumerate(changes):
        item = by_index.get(idx, {})
        results.append({
            **c,
            "change_type": item.get("change_type", "other"),
            "summary": item.get("summary", "(LLM did not return a summary for this change)"),
            "why_it_matters": item.get("why_it_matters", ""),
        })
    return results
