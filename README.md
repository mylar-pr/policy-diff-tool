# Policy Diff Tool

Paste or upload two versions of a healthcare policy or insurance document
(Evidence of Coverage, plan document, benefit summary, etc.) and get back a
plain-language summary of what changed and why it matters — new exclusions,
changed coverage limits, altered prior-authorization requirements, added or
removed benefits — instead of manually diffing dense policy language
paragraph by paragraph.

**Who'd use it:** Healthcare compliance teams tracking plan-year updates,
insurance policy analysts, or member-facing support teams that need to
quickly and accurately explain what changed in a new plan document.

## How it works

1. **Structural diff** — `POST /compare` splits each document into top-level
   sections (`SECTION N: TITLE` headers) and aligns corresponding sections
   between v1 and v2:
   - Exact (case/whitespace-insensitive) title matches first.
   - Remaining sections are matched by cosine similarity over local
     `sentence-transformers` embeddings (`all-MiniLM-L6-v2`) — this is what
     lets the tool correctly pair up a section that was **reordered** or
     **renamed** (e.g. "Behavioral Health Services" → "Mental Health and
     Substance Use Disorder Services") instead of flagging it as a spurious
     removal + addition.
   - Sections with no match above threshold are classified as added/removed;
     matched sections with identical body text (ignoring the header line) are
     `unchanged`, others are `modified`.
2. **LLM explanation** — every non-unchanged section pair is sent to MiniMax
   in a single batched call, which classifies each change (new exclusion,
   coverage limit change, prior-auth change, added/removed coverage, wording
   clarification, other) and explains in plain language what changed and who
   it affects (patient, provider, and/or payer) and how.
3. The frontend renders the result as a list of change cards: status badge,
   change-type badge, plain-language summary, "why it matters", and an
   expandable side-by-side v1/v2 view of the underlying section text.

Unchanged sections are never sent to the LLM — only real changes cost a
model call, keeping a full comparison to well under a minute.

## Tech stack

- **Backend:** FastAPI, `sentence-transformers` for local embeddings (no
  paid embeddings API), MiniMax API (OpenAI-compatible) for change
  explanation.
- **Frontend:** React + Vite. Two text areas / file uploads (`.txt`, `.md`,
  `.pdf`) → Compare → change list.
- **LLM:** [MiniMax](https://platform.minimax.io) `MiniMax-M2.7` via its
  OpenAI-compatible endpoint (`https://api.minimax.io/v1`).
- **Docker:** separate images for backend and frontend, plus a
  `docker-compose.yml`.

## Setup

### Backend

```bash
cd backend
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

cp .env.example .env
# edit .env and set MINIMAX_API_KEY=<your key>
# get a key at https://platform.minimax.io

uvicorn main:app --reload --port 8000
```

The first request will download the `all-MiniLM-L6-v2` embedding model
(~90MB), so the first comparison takes a little longer.

### Frontend

```bash
cd frontend
npm install
npm run dev   # http://localhost:5173
```

If the backend isn't on `http://localhost:8000`, copy `frontend/.env.example`
to `frontend/.env` and set `VITE_API_BASE_URL`.

### Docker

```bash
# put your key in backend/.env first (see above)
docker compose up --build
```

### Try it with the included sample data

`sample_data/policy_v1.txt` and `sample_data/policy_v2.txt` are two versions
of a synthetic (fictional insurer, no real PHI/PII) Evidence of Coverage
document with several realistic changes baked in — a new prior-auth
requirement, a shortened review SLA, a raised behavioral-health visit limit
on a renamed/reordered section, a lowered DME reimbursement cap, a new
exclusion, a reduced acupuncture visit limit, an added telehealth benefit,
and a fully removed wellness-incentive section. Paste both into the app (or
`curl` the API directly, see below) to see the tool catch all of them.

```bash
curl -s -X POST http://localhost:8000/compare \
  -F "v1_text=<sample_data/policy_v1.txt" \
  -F "v2_text=<sample_data/policy_v2.txt" | python3 -m json.tool
```

## Environment variables

| Var | Where | Default | Purpose |
|---|---|---|---|
| `MINIMAX_API_KEY` | `backend/.env` | *(required)* | MiniMax API key — **never commit this** |
| `MINIMAX_BASE_URL` | `backend/.env` | `https://api.minimax.io/v1` | MiniMax OpenAI-compatible endpoint |
| `MINIMAX_MODEL` | `backend/.env` | `MiniMax-M2.7` | Chat model used for change explanation |
| `VITE_API_BASE_URL` | `frontend/.env` | `http://localhost:8000` | Where the frontend finds the backend |

`.env` files are git-ignored; `.env.example` files show the shape without
real secrets.

## Status

Working end-to-end, verified locally against the synthetic sample
documents above: all 9 sections correctly classified (2 unchanged, 5
modified, 1 added, 1 removed), including a renamed+reordered section
correctly re-paired via embedding similarity rather than misreported as a
remove+add, and every planted coverage/prior-auth/exclusion change caught
with an accurate plain-language explanation. Full comparison completes in
~15-20 seconds.

Not yet deployed anywhere — no live demo link. Deploying (e.g. Fly.io for
the backend, Vercel for the frontend) is a manual follow-up.

**Demo GIF/video:** _TODO — add a short recording of pasting the sample v1/v2
documents and reviewing the change list here._

### Known rough edges

- Section splitting only recognizes `SECTION N: TITLE`-style headers (a
  common convention in Evidence of Coverage / plan documents); a document
  using a different structure (pure markdown headers, unnumbered
  paragraphs) falls back to treating the whole document as one section,
  which won't produce a useful section-level diff. Extending the header
  regex or adding a markdown-header/paragraph fallback would generalize
  this.
- Alignment is section-level, not clause-level — a section with one changed
  sentence and 20 unchanged ones is still sent to the LLM in full and shown
  as a single "modified" card, rather than highlighting only the changed
  clause.
- No persistence: comparisons aren't stored server-side beyond the single
  request/response, so there's no history or session to revisit.
- The frontend Docker image bakes `VITE_API_BASE_URL` in at build time
  (standard Vite behavior for static builds); pointing a built frontend
  image at a different backend URL requires rebuilding it.
