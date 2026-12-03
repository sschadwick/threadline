import { useEffect, useRef, useState } from "react";
import { api } from "./api";
import { MoltPlanForm } from "./MoltPlanForm";
import { dateLabel, sourceNames, type ApplyDashboardChange, type MoltPlan, type Project, type Session } from "./model";
import { moltCaseHref, projectHref } from "./navigation";

export function ProjectMoltCases({ project }: { project: Project }) {
  if (!project.molt_cases.length) return null;
  return <section className="continuation-section" aria-labelledby="molt-cases-heading">
    <h2 id="molt-cases-heading">MOLT Sinai cases</h2>
    <ul className="outbox-list small">
      {project.molt_cases.map((item) => <li key={item.id}>
        <a href={moltCaseHref(project.id, item.id)}>{item.revisions.at(-1)?.task}</a>
        <p className="muted">{item.next}</p>
      </li>)}
    </ul>
  </section>;
}

interface Props {
  project: Project;
  caseId: string;
  sessions: Session[];
  onApply: ApplyDashboardChange;
  onCopy: (text: string, message: string) => void;
  onResume: (session: Session) => void;
}

export function MoltCasePage({ project, caseId, sessions, onApply, onCopy, onResume }: Props) {
  const [editing, setEditing] = useState<MoltPlan>();
  const heading = useRef<HTMLHeadingElement>(null);
  const item = project.molt_cases.find((candidate) => candidate.id === caseId);
  const current = item?.revisions.at(-1);

  useEffect(() => {
    heading.current?.focus({ preventScroll: true });
    window.scrollTo(0, 0);
  }, []);

  return <article aria-labelledby="molt-case-heading">
    <a className="project-back" href={projectHref(project.id)}>Back to project</a>
    <header className="project-heading">
      <div>
        <h1 ref={heading} id="molt-case-heading" tabIndex={-1}>{current?.task ?? "Case unavailable"}</h1>
        {item && <p className="detail-meta">{project.name} / MOLT Sinai / {item.status === "triage" ? "Triage" : "Complete"}</p>}
      </div>
    </header>
    {item && current && <div className="layout single">
      <section className="panel workflow-panel" aria-labelledby="current-plan-heading">
        <h2 id="current-plan-heading">Plan revision {item.revisions.length}</h2>
        <p className="small muted"><code>{current.id}</code> / {dateLabel(current.date)}</p>
        <p className="small"><strong>Next action</strong> {item.next}</p>
        <PlanDetails plan={current} project={project} sessions={sessions} onResume={onResume} blockers={item.blockers} />
        <div className="workflow-actions">
          <button className="button primary" type="button"
            onClick={() => onCopy(item.brief, "Case handoff copied")}>Copy case handoff</button>
          {!project.archived && item.status === "triage" &&
            <button className="button secondary" type="button" onClick={() => setEditing(current)}>Revise plan</button>}
        </div>
      </section>
      {item.revisions.length > 1 && <section className="panel workflow-panel" aria-labelledby="plan-history-heading">
        <h2 id="plan-history-heading">Plan history</h2>
        {item.revisions.slice(0, -1).map((plan, index) => <details className="roadmap-history" key={plan.id}>
          <summary>Revision {index + 1} / {dateLabel(plan.date)}</summary>
          <p className="small muted"><code>{plan.id}</code></p>
          <p className="small"><strong>Task</strong> {plan.task}</p>
          <PlanDetails plan={plan} project={project} sessions={sessions} onResume={onResume} />
        </details>)}
      </section>}
      {editing && <MoltPlanForm title="Revise MOLT Sinai plan" submitLabel="Save revision" task={editing.task}
        criteria={editing.criteria} project={project} sessions={sessions} plan={editing} caseId={item.id}
        onClose={() => setEditing(undefined)} onSave={async (plan) => {
          await onApply(api.reviseMoltCase(project.id, item.id, editing.id, plan));
        }} />}
    </div>}
  </article>;
}

function PlanDetails({ plan, project, sessions, onResume, blockers = [] }: {
  plan: MoltPlan; project: Project; sessions: Session[]; onResume: (session: Session) => void; blockers?: string[];
}) {
  const session = sessions.find((item) => item.key === plan.session);
  return <>
    <p className="small molt-plan-text"><strong>Baseline or reproduction</strong><br />{plan.baseline}</p>
    <p className="small molt-plan-text"><strong>Scope</strong><br />{plan.scope}</p>
    <p className="small molt-plan-text"><strong>Target revision</strong><br /><code>{plan.target_revision}</code></p>
    <p className="small molt-plan-text"><strong>Success checks</strong><br />{plan.criteria}</p>
    <p className="small molt-plan-text"><strong>Risks</strong><br />{plan.risks}</p>
    {session ? <div className="roadmap-session">
      <button type="button" className="button secondary" onClick={() => onResume(session)}>Copy resume command</button>
      <span>{session.title} / {sourceNames[session.source]}</span>
    </div> : plan.session && <p className="small muted">Session unavailable / {plan.session}</p>}
    {plan.artifact && <p className="small molt-plan-text"><strong>Evidence</strong>{" "}
      <a href={plan.artifact.url} target="_blank" rel="noreferrer">{plan.artifact.label || plan.artifact.url}</a></p>}
    {plan.predecessors.length > 0 && <ul className="outbox-list small" aria-label="Predecessor cases">
      {plan.predecessors.map((id) => <li key={id}>
        <a href={moltCaseHref(project.id, id)}>{project.molt_cases.find((item) => item.id === id)?.revisions.at(-1)?.task ?? id}</a>
        {blockers.includes(id) && <span className="muted"> / Blocks advancement</span>}
      </li>)}
    </ul>}
  </>;
}
