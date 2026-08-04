import os
from typing import Optional

from dotenv import load_dotenv

load_dotenv()

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

import diff_engine
from minimax_client import explain_changes

app = FastAPI(title="Policy Diff Tool")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/health")
def health():
    return {"status": "ok"}


async def _extract(text_field: Optional[str], file_field: Optional[UploadFile], label: str) -> str:
    if file_field is not None:
        file_bytes = await file_field.read()
        try:
            return diff_engine.extract_text(file_field.filename, file_bytes)
        except Exception as e:
            raise HTTPException(400, f"Failed to extract text from {label} file: {e}")
    if text_field:
        return text_field
    raise HTTPException(400, f"Provide either {label}_text or a {label}_file upload")


@app.post("/compare")
async def compare(
    v1_text: Optional[str] = Form(None),
    v2_text: Optional[str] = Form(None),
    v1_file: Optional[UploadFile] = File(None),
    v2_file: Optional[UploadFile] = File(None),
):
    v1 = await _extract(v1_text, v1_file, "v1")
    v2 = await _extract(v2_text, v2_file, "v2")

    result = diff_engine.compare_documents(v1, v2)
    changes = result["changes"]

    changed = [c for c in changes if c["status"] != "unchanged"]
    unchanged = [c for c in changes if c["status"] == "unchanged"]

    if changed:
        if not os.environ.get("MINIMAX_API_KEY"):
            raise HTTPException(500, "MINIMAX_API_KEY is not configured on the server")
        try:
            changed = explain_changes(changed)
        except RuntimeError as e:
            raise HTTPException(500, str(e))

    ordered = []
    ci, ui = 0, 0
    for c in changes:
        if c["status"] == "unchanged":
            ordered.append(unchanged[ui])
            ui += 1
        else:
            ordered.append(changed[ci])
            ci += 1

    return {
        "session_id": result["session_id"],
        "stats": {
            "total_sections": len(changes),
            "unchanged": len(unchanged),
            "modified": len([c for c in changes if c["status"] == "modified"]),
            "added": len([c for c in changes if c["status"] == "added"]),
            "removed": len([c for c in changes if c["status"] == "removed"]),
        },
        "changes": ordered,
    }
