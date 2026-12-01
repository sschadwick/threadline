import { FormDialog } from "./Dialogs";
import type { MoltPlan, MoltPlanDraft, Project, Session } from "./model";

interface Props {
  title: string;
  submitLabel: string;
  project: Project;
  sessions: Session[];
  task: string;
  criteria: string;
  plan?: MoltPlan;
  caseId?: string;
  onClose: () => void;
  onSave: (plan: MoltPlanDraft) => Promise<void>;
}

export function MoltPlanForm({ title, submitLabel, project, sessions, task, criteria, plan, caseId, onClose, onSave }: Props) {
  const predecessors = project.molt_cases.filter((item) => item.id !== caseId);
  return <FormDialog id="molt-plan-dialog" formId="molt-plan-form" title={title} submitLabel={submitLabel}
    onClose={onClose} onSubmit={(values) => onSave({
      task: String(values.get("task")), baseline: String(values.get("baseline")), scope: String(values.get("scope")),
      target_revision: String(values.get("target_revision")), criteria: String(values.get("criteria")), risks: String(values.get("risks")),
      session: String(values.get("session") ?? "") || null, predecessors: values.getAll("predecessors").map(String),
      url: String(values.get("url")), label: String(values.get("label")),
    })}>
    <label>Task <textarea name="task" rows={2} required maxLength={1000} defaultValue={task} readOnly={!plan} /></label>
    <label>Baseline or reproduction <textarea name="baseline" rows={3} required maxLength={1600} defaultValue={plan?.baseline} /></label>
    <label>Scope <textarea name="scope" rows={3} required maxLength={1600} defaultValue={plan?.scope} /></label>
    <label>Target revision <input name="target_revision" required maxLength={120} defaultValue={plan?.target_revision} /></label>
    <label>Success checks <textarea name="criteria" rows={3} required maxLength={1600}
      defaultValue={criteria} readOnly={!plan} /></label>
    <label>Risks <textarea name="risks" rows={2} required maxLength={1600} defaultValue={plan?.risks} /></label>
    <p className="small muted">Add a source session or an evidence URL.</p>
    <label>Source session <select name="session" defaultValue={plan?.session ?? ""}>
      <option value="">None</option>
      {plan?.session && !sessions.some((session) => session.key === plan.session) &&
        <option value={plan.session}>Unavailable session ({plan.session})</option>}
      {sessions.map((session) => <option key={session.key} value={session.key}>{session.title}</option>)}
    </select></label>
    <div className="form-pair">
      <label>Evidence URL <input name="url" type="url" maxLength={2000} defaultValue={plan?.artifact?.url} /></label>
      <label>Evidence label <input name="label" maxLength={120} defaultValue={plan?.artifact?.label} /></label>
    </div>
    {predecessors.length > 0 && <fieldset className="suggestion-sessions"><legend>Predecessor cases</legend>
      {predecessors.map((item) => <label key={item.id}>
        <input name="predecessors" type="checkbox" value={item.id} defaultChecked={plan?.predecessors.includes(item.id)} />
        <span>{item.revisions.at(-1)?.task}</span>
      </label>)}
    </fieldset>}
  </FormDialog>;
}
