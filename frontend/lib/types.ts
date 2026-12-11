export type Role = "admin" | "recruiter" | "hiring_manager" | "viewer";
export type Stage = "new" | "shortlisted" | "interview" | "offer" | "hired" | "declined";
export type Recommendation = "shortlist" | "review" | "not_a_match";

export type User = { id: string; email: string; role: Role; is_active: boolean };

export type JobSpec = { title: string; description: string; must_have: string[]; nice_to_have: string[]; min_years: number };
export type Job = { id: string; title: string; spec: JobSpec; spec_confirmed: boolean; is_open: boolean; created_at: string };

export type Batch = {
  id: string;
  job_id: string;
  status: "queued" | "processing" | "done" | "failed";
  total: number;
  scored: number;
  duplicates: number;
  errors: string[];
  llm_cost_usd: number;
  created_at: string;
  finished_at: string | null;
};

export type CandidateSummary = {
  id: string;
  job_id: string;
  display_name: string;
  stage: Stage;
  score_total: number;
  confidence: number;
  recommendation: Recommendation;
  flags: string[];
  explanation: string;
};

export type SkillMatch = { skill: string; required: boolean; found: boolean; in_context: boolean; evidence: string | null };
export type Evidence = { dimension: string; quote: string; verified: boolean };

export type CandidateDetail = CandidateSummary & {
  breakdown: { skills: number; semantic: number; experience: number; rubric: number | null };
  skill_matches: SkillMatch[];
  evidence: Evidence[];
  years_experience: number;
  injection_findings: { kind: string; detail: string }[];
  hidden_while_scoring: Record<string, number>;
  redacted_text: string;
  model_version: string | null;
  prompt_version: string | null;
  history: { from_stage: Stage; to_stage: Stage; note: string | null; actor_id: string; at: string }[];
};

export type AuditEntry = {
  id: string;
  actor_id: string | null;
  action: string;
  target_type: string | null;
  target_id: string | null;
  detail: Record<string, unknown>;
  request_id: string | null;
  at: string;
};

export type Page<T> = { items: T[]; total: number; limit: number; offset: number };

export const PERMS = {
  writeJobs: ["admin", "recruiter"],
  upload: ["admin", "recruiter"],
  stage: ["admin", "recruiter", "hiring_manager"],
  erase: ["admin"],
  audit: ["admin", "viewer"],
  users: ["admin"],
} satisfies Record<string, Role[]>;

export function can(role: Role | undefined, perm: keyof typeof PERMS): boolean {
  return !!role && (PERMS[perm] as Role[]).includes(role);
}
