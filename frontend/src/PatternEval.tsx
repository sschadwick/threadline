import { useRef, useState, type FormEvent } from "react";
import { api } from "./api";
import { errorText, shortDate, sourceNames, type ApplyDashboardChange, type DashboardState, type KickoffEval,
  type KickoffPreview, type PatternEvalDraft, type SessionSource } from "./model";

export function PatternEvalForm({ project, item, patterns, providers, runnerRunning, onApply }: {
  project: string;
  item: KickoffEval;
  patterns: DashboardState["patterns"];
  providers: SessionSource[];
  runnerRunning: boolean;
  onApply: ApplyDashboardChange;
}) {
  const toggle = useRef<HTMLButtonElement>(null);
  const [open, setOpen] = useState(false);
  const [preview, setPreview] = useState<{ draft: PatternEvalDraft; result: KickoffPreview }>();
  const [pending, setPending] = useState<"preview" | "launch">();
  const [error, setError] = useState("");

  function reset() {
    setPreview(undefined);
    setError("");
  }

  async function prepare(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const fields = new FormData(event.currentTarget);
    const draft = { project, eval: item.id, pattern: String(fields.get("pattern")),
      provider: fields.get("provider") as SessionSource };
    reset();
    setPending("preview");
    try {
      setPreview({ draft, result: await api.previewKickoff(draft) });
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setPending(undefined);
    }
  }

  async function launch() {
    if (!preview || runnerRunning) return;
    setPending("launch");
    setError("");
    try {
      await onApply(api.launch(preview.draft, preview.result));
      setPreview(undefined);
      setOpen(false);
      requestAnimationFrame(() => toggle.current?.focus());
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setPending(undefined);
    }
  }

  return <div className="kickoff-preview">
    <button className="button secondary" type="button" ref={toggle} aria-expanded={open} disabled={Boolean(pending)}
      onClick={() => { reset(); setOpen(!open); }}>{open ? "Close pattern eval" : "Run against a pattern"}</button>
    {open && <>
      <form className="kickoff-form" onSubmit={prepare} onChange={reset}>
        <fieldset disabled={Boolean(pending)}>
          <legend>{item.name}</legend>
          <label>Pattern <select name="pattern" required defaultValue="">
            <option value="">Choose a pattern</option>
            {patterns.map((pattern) => <option key={pattern.id} value={pattern.id}>
              {pattern.title} (revision {pattern.revision})
            </option>)}
          </select></label>
          <label>Runner <select name="provider" required>
            {providers.map((provider) => <option key={provider} value={provider}>{sourceNames[provider]}</option>)}
          </select></label>
          <button className="button secondary" type="submit">
            {pending === "preview" ? "Preparing..." : "Preview pattern eval"}
          </button>
        </fieldset>
      </form>
      {preview && <>
        <label>Frozen eval brief <textarea readOnly rows={8} value={preview.result.brief} /></label>
        <button className="button primary" type="button" disabled={Boolean(pending) || runnerRunning}
          onClick={() => void launch()}>{pending === "launch" ? "Starting..." : "Start eval"}</button>
        {runnerRunning && <p className="muted">A runner session is already in progress.</p>}
      </>}
      {error && <p className="form-error" role="alert">{error}</p>}
    </>}
  </div>;
}

export function PatternEvalHistory({ item }: { item: KickoffEval }) {
  if (!item.pattern_runs.length) return null;
  return <div className="kickoff-preview" aria-live="polite">
    <h4>Pattern runs</h4>
    <ol className="outbox-list">
      {item.pattern_runs.map((run) => {
        const status = run.result ? (run.result.passed ? "Passed" : "Failed") :
          { running: "Running", failed: "Execution failed", interrupted: "Interrupted", completed: "Completed" }[run.status];
        return <li key={run.id}>
          <strong>{run.pattern_title} (revision {run.pattern_revision})</strong>
          <p className="muted">{sourceNames[run.provider]} / {shortDate(run.started)} &middot; <strong>{status}</strong></p>
          <p>Reported models: {run.models.length ? run.models.join(", ") : "Unknown"}</p>
          {run.error && <p className="form-error">{run.error}</p>}
          {run.result && <ul>{run.result.assertions.map((assertion) => <li key={assertion.name}>
            {assertion.passed ? "Pass" : "Fail"} &middot; {assertion.name}
          </li>)}</ul>}
          <details className="eval-result">
            <summary>Brief and evidence</summary>
            <p>Expected revision <code>{item.expected_decision}</code></p>
            <p>Expected evidence <span className="evidence">{run.expected_evidence}</span></p>
            {run.result && <>
              <p>Returned revision <code>{run.result.output.decision ?? "None"}</code></p>
              <p>Returned evidence <span className="evidence">{run.result.output.evidence ?? "None"}</span></p>
            </>}
            <pre>{run.brief}</pre>
          </details>
        </li>;
      })}
    </ol>
  </div>;
}
