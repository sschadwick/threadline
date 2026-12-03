import type {
  DashboardState, DecisionDraft, EvalDraft, KickoffDraft, KickoffPreview, ProjectDraft, ProjectDraftRequest, ProjectFields,
  PatternEvalDraft, ProjectStateChange, Proposal, ReviewAction, RoadmapLocation, SessionEvidence, SessionSource,
} from "./model";
import type { MoltPlanDraft } from "./model";

async function request<T = DashboardState>(path: string, body?: object, signal?: AbortSignal): Promise<T> {
  const response = await fetch(path, body === undefined ? { signal } : {
    signal,
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  const result = await response.json();
  if (!response.ok) throw new Error(result.error || "Request failed.");
  return result;
}

export const api = {
  roadmap: (project: string, change: object) => request("/api/roadmap", { project, ...change }),
  analyzeProgress: (project: string, context: object) => request("/api/roadmap-analyze", { project, ...context }),
  load: () => request("/api/state"),
  refresh: () => request("/api/refresh", {}),
  saveProject: (draft: ProjectDraft) => request("/api/project", draft),
  draftProject: (context: ProjectDraftRequest, signal: AbortSignal) => request<ProjectFields>("/api/project-draft", context, signal),
  reviewSuggestion: (suggestion: string, dismissed: boolean) => request("/api/suggestion", { suggestion, dismissed }),
  setProjectState: (id: string, change: ProjectStateChange) => request("/api/project-state", { id, ...change }),
  setContinuation: (id: string, session: string | null) => request("/api/project-pin", { id, session }),
  linkSession: (session: string, id: string | null) => request("/api/link", { session, id }),
  saveDecision: (id: string, draft: DecisionDraft) => request("/api/decision", { id, ...draft }),
  saveEval: (id: string, draft: EvalDraft) => request("/api/eval", { id, ...draft }),
  replay: (id: string, evalId: string) => request("/api/replay", { id, case: evalId }),
  previewKickoff: (draft: KickoffDraft | PatternEvalDraft) => request<KickoffPreview>("/api/kickoff", draft),
  launch: (draft: KickoffDraft | PatternEvalDraft, preview: KickoffPreview) => request("/api/launch", {
    ...draft, digest: preview.digest, request_id: preview.request_id,
  }),
  previewAudit: (project: string, location: RoadmapLocation) =>
    request<KickoffPreview>("/api/kickoff", { project, ...location, audit: true }),
  startAudit: (project: string, location: RoadmapLocation, preview: KickoffPreview) =>
    request("/api/launch", { project, ...location, audit: true, digest: preview.digest, request_id: preview.request_id }),
  runCandidateCheck: (project: string, location: RoadmapLocation) =>
    request("/api/candidate-check", { project, ...location }),
  acceptAudit: (run: string) => request("/api/review", { run, proposal: "audit", action: "accept" }),
  review: (run: string, proposal: Proposal, action: ReviewAction) => request("/api/review", { run, proposal, action }),
  acknowledge: (run: string) => request("/api/run-acknowledge", { run }),
  sessionEvidence: (project: string, sessions: string[]) => request<SessionEvidence>("/api/session-review-context", { project, sessions }),
  analyzeSessions: (project: string, provider: SessionSource, sessions: string[]) => request("/api/session-review", { project, provider, sessions }),
  applySessionReview: (project: string, review: string, decisions: string[], evals: string[]) =>
    request("/api/session-review-apply", { project, review, decisions, evals }),
  dismissSessionReview: (project: string, review: string) => request("/api/session-review-dismiss", { project, review }),
  openMoltCase: (draft: KickoffDraft, preview: KickoffPreview, plan: MoltPlanDraft) =>
    request("/api/molt-case", {
      project: draft.project, kickoff: { ...draft, digest: preview.digest, request_id: preview.request_id }, plan,
    }),
  reviseMoltCase: (project: string, caseId: string, revision: string, plan: MoltPlanDraft) =>
    request("/api/molt-case", { project, case: caseId, revision, plan }),
};
