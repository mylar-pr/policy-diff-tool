"""Document ingestion, section splitting, and version alignment.

Splits each policy document into top-level sections (e.g. "SECTION 3: ...")
and aligns corresponding sections between v1 and v2: first by exact title
match, then — for sections that were reordered or renamed — by cosine
similarity over local sentence-transformer embeddings. Unmatched sections are
classified as added/removed.
"""
import io
import re
import uuid

import numpy as np
from pypdf import PdfReader
from sentence_transformers import SentenceTransformer

SECTION_HEADER_RE = re.compile(r"^\s*SECTION\s+(\d+)\s*[:.]\s*(.+?)\s*$", re.IGNORECASE)
MATCH_THRESHOLD = 0.55

_embedder = None


def get_embedder():
    global _embedder
    if _embedder is None:
        _embedder = SentenceTransformer("all-MiniLM-L6-v2")
    return _embedder


def extract_text(filename: str, file_bytes: bytes) -> str:
    if filename and filename.lower().endswith(".pdf"):
        reader = PdfReader(io.BytesIO(file_bytes))
        pages = [page.extract_text() or "" for page in reader.pages]
        return "\n".join(pages)
    return file_bytes.decode("utf-8", errors="ignore")


def split_sections(text: str) -> list:
    """Split a policy document into top-level sections keyed on "SECTION N: TITLE"
    headers. Falls back to treating the whole document as one section if no
    headers are found."""
    lines = text.splitlines()
    headers = []  # (line_idx, number, title)
    for i, line in enumerate(lines):
        m = SECTION_HEADER_RE.match(line)
        if m:
            headers.append((i, m.group(1), m.group(2).strip()))

    if not headers:
        body = text.strip()
        return [{"id": "doc", "title": "Full Document", "text": body}] if body else []

    sections = []
    for idx, (line_idx, number, title) in enumerate(headers):
        end = headers[idx + 1][0] if idx + 1 < len(headers) else len(lines)
        body = "\n".join(lines[line_idx:end]).strip()
        sections.append({"id": f"section-{number}", "title": title, "text": body})
    return sections


def _norm(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def _norm_body(text: str) -> str:
    """Normalize section text for change detection, ignoring the leading
    "SECTION N: TITLE" header line so pure renumbering/reordering (no content
    change) doesn't register as "modified"."""
    lines = text.splitlines()
    if lines and SECTION_HEADER_RE.match(lines[0]):
        lines = lines[1:]
    return _norm("\n".join(lines))


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", title.lower()).strip()


def align_sections(v1_sections: list, v2_sections: list) -> list:
    """Return a list of aligned change records covering every v1/v2 section:
    {status: unchanged|modified|added|removed, title, v1_text, v2_text}."""
    v1_remaining = list(range(len(v1_sections)))
    v2_remaining = list(range(len(v2_sections)))
    pairs = []  # (v1_idx, v2_idx)

    # Pass 1: exact (normalized) title match.
    v1_by_title = {}
    for i in v1_remaining:
        v1_by_title.setdefault(_norm_title(v1_sections[i]["title"]), []).append(i)

    still_unmatched_v2 = []
    for j in v2_remaining:
        key = _norm_title(v2_sections[j]["title"])
        candidates = v1_by_title.get(key)
        if candidates:
            i = candidates.pop(0)
            pairs.append((i, j))
        else:
            still_unmatched_v2.append(j)

    matched_v1 = {i for i, _ in pairs}
    v1_remaining = [i for i in v1_remaining if i not in matched_v1]
    v2_remaining = still_unmatched_v2

    # Pass 2: embedding similarity for reordered/renamed sections.
    if v1_remaining and v2_remaining:
        embedder = get_embedder()
        v1_texts = [f"{v1_sections[i]['title']}\n{v1_sections[i]['text']}" for i in v1_remaining]
        v2_texts = [f"{v2_sections[j]['title']}\n{v2_sections[j]['text']}" for j in v2_remaining]
        v1_emb = embedder.encode(v1_texts, normalize_embeddings=True)
        v2_emb = embedder.encode(v2_texts, normalize_embeddings=True)
        sims = np.asarray(v1_emb) @ np.asarray(v2_emb).T  # (len(v1_remaining), len(v2_remaining))

        used_v1, used_v2 = set(), set()
        flat = sorted(
            ((sims[a][b], a, b) for a in range(len(v1_remaining)) for b in range(len(v2_remaining))),
            key=lambda x: -x[0],
        )
        for score, a, b in flat:
            if score < MATCH_THRESHOLD:
                break
            if a in used_v1 or b in used_v2:
                continue
            used_v1.add(a)
            used_v2.add(b)
            pairs.append((v1_remaining[a], v2_remaining[b]))

        v1_remaining = [v1_remaining[a] for a in range(len(v1_remaining)) if a not in used_v1]
        v2_remaining = [v2_remaining[b] for b in range(len(v2_remaining)) if b not in used_v2]

    changes = []
    for i, j in pairs:
        v1_sec, v2_sec = v1_sections[i], v2_sections[j]
        status = "unchanged" if _norm_body(v1_sec["text"]) == _norm_body(v2_sec["text"]) else "modified"
        changes.append({
            "status": status,
            "title": v2_sec["title"],
            "v1_title": v1_sec["title"],
            "v2_title": v2_sec["title"],
            "v1_text": v1_sec["text"],
            "v2_text": v2_sec["text"],
        })

    for i in v1_remaining:
        v1_sec = v1_sections[i]
        changes.append({
            "status": "removed",
            "title": v1_sec["title"],
            "v1_title": v1_sec["title"],
            "v2_title": None,
            "v1_text": v1_sec["text"],
            "v2_text": None,
        })

    for j in v2_remaining:
        v2_sec = v2_sections[j]
        changes.append({
            "status": "added",
            "title": v2_sec["title"],
            "v1_title": None,
            "v2_title": v2_sec["title"],
            "v1_text": None,
            "v2_text": v2_sec["text"],
        })

    # Stable-ish ordering: by v2 position when known, then v1 position, then title.
    v2_order = {id(c): idx for idx, c in enumerate(v2_sections)}

    def sort_key(c):
        if c["status"] != "removed":
            for idx, sec in enumerate(v2_sections):
                if sec["title"] == c["v2_title"] and sec["text"] == c["v2_text"]:
                    return (0, idx)
        return (1, 0)

    changes.sort(key=sort_key)
    return changes


def compare_documents(v1_text: str, v2_text: str) -> dict:
    session_id = str(uuid.uuid4())
    v1_sections = split_sections(v1_text)
    v2_sections = split_sections(v2_text)
    changes = align_sections(v1_sections, v2_sections)
    return {
        "session_id": session_id,
        "changes": changes,
        "num_v1_sections": len(v1_sections),
        "num_v2_sections": len(v2_sections),
    }
