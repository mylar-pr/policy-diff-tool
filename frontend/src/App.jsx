import { useState } from "react";

const API_BASE = import.meta.env.VITE_API_BASE_URL || "http://localhost:8000";

const STATUS_LABEL = {
  modified: "Modified",
  added: "Added",
  removed: "Removed",
  unchanged: "Unchanged",
};

const CHANGE_TYPE_LABEL = {
  new_exclusion: "New exclusion",
  coverage_limit_change: "Coverage limit change",
  prior_auth_change: "Prior-auth change",
  added_coverage: "Added coverage",
  removed_coverage: "Removed coverage",
  wording_clarification: "Wording clarification",
  other: "Other",
};

function ChangeCard({ change }) {
  const [expanded, setExpanded] = useState(false);

  if (change.status === "unchanged") {
    return (
      <div className="change-card unchanged">
        <div className="change-header" onClick={() => setExpanded((e) => !e)}>
          <span className="badge unchanged">Unchanged</span>
          <span className="change-title">{change.title}</span>
          <span className="toggle">{expanded ? "▲" : "▼"}</span>
        </div>
        {expanded && <div className="change-body"><pre>{change.v1_text}</pre></div>}
      </div>
    );
  }

  return (
    <div className={`change-card ${change.status}`}>
      <div className="change-header" onClick={() => setExpanded((e) => !e)}>
        <span className={`badge ${change.status}`}>{STATUS_LABEL[change.status]}</span>
        {change.change_type && (
          <span className="badge type">{CHANGE_TYPE_LABEL[change.change_type] || change.change_type}</span>
        )}
        <span className="change-title">{change.title}</span>
        <span className="toggle">{expanded ? "▲" : "▼"}</span>
      </div>

      <div className="change-summary">
        <p className="summary-text">{change.summary}</p>
        {change.why_it_matters && (
          <p className="why-it-matters">
            <strong>Why it matters:</strong> {change.why_it_matters}
          </p>
        )}
      </div>

      {expanded && (
        <div className="change-body two-col">
          {change.v1_text != null && (
            <div className="col">
              <div className="col-label">v1</div>
              <pre>{change.v1_text}</pre>
            </div>
          )}
          {change.v2_text != null && (
            <div className="col">
              <div className="col-label">v2</div>
              <pre>{change.v2_text}</pre>
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function App() {
  const [v1Text, setV1Text] = useState("");
  const [v2Text, setV2Text] = useState("");
  const [v1FileName, setV1FileName] = useState(null);
  const [v2FileName, setV2FileName] = useState(null);
  const [v1File, setV1File] = useState(null);
  const [v2File, setV2File] = useState(null);

  const [result, setResult] = useState(null);
  const [comparing, setComparing] = useState(false);
  const [error, setError] = useState(null);

  function handleFilePick(setFile, setFileName, setText) {
    return (e) => {
      const file = e.target.files?.[0];
      if (!file) return;
      setFile(file);
      setFileName(file.name);
      setText("");
    };
  }

  async function handleCompare(e) {
    e.preventDefault();
    const hasV1 = v1File || v1Text.trim();
    const hasV2 = v2File || v2Text.trim();
    if (!hasV1 || !hasV2) return;

    setComparing(true);
    setError(null);
    setResult(null);

    try {
      const form = new FormData();
      if (v1File) form.append("v1_file", v1File);
      else form.append("v1_text", v1Text);
      if (v2File) form.append("v2_file", v2File);
      else form.append("v2_text", v2Text);

      const res = await fetch(`${API_BASE}/compare`, { method: "POST", body: form });
      const data = await res.json();
      if (!res.ok) throw new Error(data.detail || "Failed to compare documents");
      setResult(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setComparing(false);
    }
  }

  const canCompare = (v1File || v1Text.trim()) && (v2File || v2Text.trim()) && !comparing;

  return (
    <div className="app">
      <header>
        <h1>Policy Diff Tool</h1>
        <p className="subtitle">
          Paste or upload two versions of a healthcare policy document to see what
          changed and why it matters.
        </p>
      </header>

      <form className="compare-form" onSubmit={handleCompare}>
        <div className="doc-inputs">
          <div className="doc-input">
            <div className="doc-input-label">
              <span>Version 1 (old)</span>
              <label className="file-pick">
                {v1FileName || "Upload file…"}
                <input
                  type="file"
                  accept=".txt,.md,.pdf"
                  onChange={handleFilePick(setV1File, setV1FileName, setV1Text)}
                />
              </label>
            </div>
            <textarea
              placeholder="Paste the old policy text here…"
              value={v1Text}
              onChange={(e) => {
                setV1Text(e.target.value);
                setV1File(null);
                setV1FileName(null);
              }}
              disabled={comparing}
              rows={14}
            />
          </div>

          <div className="doc-input">
            <div className="doc-input-label">
              <span>Version 2 (new)</span>
              <label className="file-pick">
                {v2FileName || "Upload file…"}
                <input
                  type="file"
                  accept=".txt,.md,.pdf"
                  onChange={handleFilePick(setV2File, setV2FileName, setV2Text)}
                />
              </label>
            </div>
            <textarea
              placeholder="Paste the new policy text here…"
              value={v2Text}
              onChange={(e) => {
                setV2Text(e.target.value);
                setV2File(null);
                setV2FileName(null);
              }}
              disabled={comparing}
              rows={14}
            />
          </div>
        </div>

        <button type="submit" disabled={!canCompare}>
          {comparing ? "Comparing… (~10-20s)" : "Compare"}
        </button>
      </form>

      {error && <div className="error-banner">{error}</div>}

      {result && (
        <div className="results">
          <div className="stats-banner">
            {result.stats.total_sections} sections —{" "}
            <strong>{result.stats.modified}</strong> modified,{" "}
            <strong>{result.stats.added}</strong> added,{" "}
            <strong>{result.stats.removed}</strong> removed,{" "}
            {result.stats.unchanged} unchanged.
          </div>
          <div className="change-list">
            {result.changes.map((c, i) => (
              <ChangeCard key={i} change={c} />
            ))}
          </div>
        </div>
      )}
    </div>
  );
}
