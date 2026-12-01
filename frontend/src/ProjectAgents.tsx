import { useRef, useState } from "react";
import { api } from "./api";
import { FormDialog } from "./Dialogs";
import { errorText, sourceNames, type ApplyDashboardChange, type Project, type ProjectAgent, type Session } from "./model";

const roleNames: Record<ProjectAgent["role"], string> = { producer: "Producer", auditor: "Auditor" };

export function ProjectAgents({ project, sessions, onApply }: {
  project: Project; sessions: Session[]; onApply: ApplyDashboardChange;
}) {
  const [editing, setEditing] = useState<ProjectAgent | "new">();
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState("");
  const add = useRef<HTMLButtonElement>(null);
  const assignment = editing === "new" ? undefined : editing;
  const inferred = new Set<string>();
  if (!project.agents.length) {
    for (const milestone of project.roadmap) {
      for (const item of milestone.items) {
        const candidate = item.audit_candidate;
        if (!candidate) continue;
        const producer = sessions.find((session) => session.key === candidate.producer);
        if (producer) inferred.add(`Producer - ${sourceNames[producer.source]}`);
        inferred.add(`Auditor - ${sourceNames[candidate.auditor]}`);
      }
    }
  }

  async function remove(agent: ProjectAgent) {
    setRemoving(true);
    setError("");
    try {
      await onApply(api.removeProjectAgent(project.id, agent.id));
      requestAnimationFrame(() => add.current?.focus());
    } catch (failure) {
      setError(errorText(failure));
    } finally {
      setRemoving(false);
    }
  }

  if (project.archived && !project.agents.length && !inferred.size) return null;
  return <section className="checkpoint" aria-labelledby="project-agents-heading">
    <div className="section-heading">
      <h2 id="project-agents-heading">Project agents</h2>
      {!project.archived && <button ref={add} type="button" className="button secondary" disabled={removing}
        onClick={() => setEditing("new")}>Add agent</button>}
    </div>
    {(project.agents.length > 0 || inferred.size > 0) && <ul className="decision-list">
      {[...inferred].map((agent) => <li key={agent}>{agent}</li>)}
      {project.agents.map((agent) => <li key={agent.id}>
        <h3>{agent.name}</h3>
        <p>{roleNames[agent.role]} - {sourceNames[agent.provider]}</p>
        {!project.archived && <div className="decision-actions">
          <button type="button" className="button secondary" aria-label={`Edit ${agent.name}`} disabled={removing}
            onClick={() => setEditing(agent)}>Edit</button>
          <button type="button" className="button secondary" aria-label={`Remove ${agent.name}`} disabled={removing}
            onClick={() => void remove(agent)}>Remove</button>
        </div>}
      </li>)}
    </ul>}
    {error && <p role="alert" className="form-error">{error}</p>}
    {editing && !project.archived && <FormDialog id="project-agent-dialog" formId="project-agent-form"
      title={assignment ? "Edit agent assignment" : "Add agent assignment"} submitLabel="Save assignment"
      onClose={() => setEditing(undefined)} onSubmit={async (fields) => {
        await onApply(api.saveProjectAgent(project.id, assignment?.id, {
          name: String(fields.get("name")), role: fields.get("role") as ProjectAgent["role"],
          provider: fields.get("provider") as ProjectAgent["provider"],
        }));
      }}>
      <label>Name <input name="name" required maxLength={80} defaultValue={assignment?.name} /></label>
      <label>Role <select name="role" defaultValue={assignment?.role ?? "producer"}>
        {Object.entries(roleNames).map(([role, label]) => <option key={role} value={role}>{label}</option>)}
      </select></label>
      <label>Provider <select name="provider" defaultValue={assignment?.provider ?? "codex"}>
        {Object.entries(sourceNames).map(([provider, label]) => <option key={provider} value={provider}>{label}</option>)}
      </select></label>
    </FormDialog>}
  </section>;
}
