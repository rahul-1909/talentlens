"use client";

import { useParams, useRouter } from "next/navigation";
import { useState } from "react";
import { api, ApiError, useApi } from "@/lib/api";
import { can, type CandidateDetail, type Stage } from "@/lib/types";
import {
  Badge,
  Button,
  Card,
  Empty,
  ErrorNote,
  FLAG_TEXT,
  RECOMMENDATION,
  STAGE_LABEL,
  ScoreBar,
  formatDate,
  inputClass,
  PageHeader,
} from "@/components/ui";
import { useMe } from "../../shell";

// Mirrors the API's rules; the API enforces them.
const NEXT: Record<Stage, Stage[]> = {
  new: ["shortlisted", "declined"],
  shortlisted: ["interview", "declined", "new"],
  interview: ["offer", "declined"],
  offer: ["hired", "declined"],
  hired: [],
  declined: ["new"],
};
const ACTION: Record<Stage, string> = {
  new: "Move back to new",
  shortlisted: "Shortlist",
  interview: "Move to interview",
  offer: "Make offer",
  hired: "Mark hired",
  declined: "Decline",
};
const REVEALED: Stage[] = ["shortlisted", "interview", "offer", "hired"];

const SIGNALS = [
  { key: "skills", label: "Skills", weight: "45%", help: "Coverage of the confirmed skills. Skills used in real work count fully; skills only listed count half." },
  { key: "rubric", label: "AI judge", weight: "25%", help: "Depth, impact and relevance, scored by an AI judge whose every quote is checked against the resume." },
  { key: "semantic", label: "Similarity", weight: "15%", help: "How closely the resume's language matches the job description." },
  { key: "experience", label: "Experience", weight: "15%", help: "Years in relevant roles against the minimum. More is never penalised." },
] as const;

const HIDDEN_LABEL: Record<string, string> = {
  NAME: "name",
  EMAIL: "e-mail",
  PHONE: "phone",
  URL: "links",
  ADDRESS: "address",
  INSTITUTION: "school",
  GENDER: "gendered words",
  AGE: "age",
  DOB: "date of birth",
};

function Decision({ c, onChanged }: { c: CandidateDetail; onChanged: () => void }) {
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState<Stage | null>(null);
  const [error, setError] = useState<ApiError | null>(null);

  async function move(to: Stage) {
    setBusy(to);
    setError(null);
    try {
      await api(`/candidates/${c.id}/stage`, { method: "POST", body: JSON.stringify({ to, note: note.trim() || null }) });
      setNote("");
      onChanged();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(null);
    }
  }

  const options = NEXT[c.stage];
  return (
    <Card title="Decision">
      {options.length ? (
        <div className="space-y-3">
          <textarea
            value={note}
            onChange={(e) => setNote(e.target.value)}
            maxLength={2000}
            rows={3}
            placeholder="Why? (recorded in the audit log)"
            className={inputClass}
          />
          <div className="flex flex-wrap gap-2">
            {options.map((s) => (
              <Button key={s} variant={s === "declined" ? "danger" : s === "new" ? "secondary" : "primary"} disabled={!!busy} onClick={() => move(s)}>
                {busy === s ? "Saving…" : ACTION[s]}
              </Button>
            ))}
          </div>
          <ErrorNote error={error} />
        </div>
      ) : (
        <p className="text-sm text-muted">Hired. No further steps.</p>
      )}
      {c.history.length > 0 && (
        <ol className="mt-5 space-y-3 border-t border-line pt-4 text-sm">
          {c.history.map((h, i) => (
            <li key={i}>
              <div>
                {STAGE_LABEL[h.from_stage]} → <span className="font-medium">{STAGE_LABEL[h.to_stage]}</span>
                <span className="ml-2 text-xs text-muted">{formatDate(h.at)}</span>
              </div>
              {h.note && <p className="mt-0.5 text-muted">“{h.note}”</p>}
            </li>
          ))}
        </ol>
      )}
    </Card>
  );
}

export default function CandidatePage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const me = useMe();
  const { data: c, error, reload } = useApi<CandidateDetail>(`/candidates/${id}`);
  const [eraseError, setEraseError] = useState<ApiError | null>(null);

  if (error) return <ErrorNote error={error} />;
  if (!c) return <Empty>Loading…</Empty>;

  const rec = RECOMMENDATION[c.recommendation];
  const required = c.skill_matches.filter((m) => m.required);
  const optional = c.skill_matches.filter((m) => !m.required);
  const hidden = Object.keys(c.hidden_while_scoring).map((k) => HIDDEN_LABEL[k] ?? k.toLowerCase());

  async function erase() {
    if (!confirm("Erase this candidate? The file, text, score and history are deleted for good. Only a record that an erasure happened is kept.")) return;
    try {
      await api(`/candidates/${c!.id}?reason=candidate_request`, { method: "DELETE" });
      router.push(`/jobs/${c!.job_id}`);
    } catch (e) {
      setEraseError(e as ApiError);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader
        title={c.display_name}
        back={{ href: `/jobs/${c.job_id}`, label: "Ranking" }}
        meta={
          <>
            <Badge tone={rec?.tone}>{rec?.label}</Badge>
            <Badge>{STAGE_LABEL[c.stage]}</Badge>
          </>
        }
      />

      <div className="grid gap-6 lg:grid-cols-[minmax(0,1fr)_340px]">
        <div className="min-w-0 space-y-6">
          <Card>
            <div className="flex items-start gap-6">
              <div
                className="grid h-24 w-24 shrink-0 place-items-center rounded-full"
                style={{
                  background: `conic-gradient(var(--color-${rec?.tone === "good" ? "good" : rec?.tone === "warn" ? "warn" : "accent"}) ${c.score_total * 3.6}deg, var(--color-line-2) 0)`,
                }}
              >
                <div className="grid h-[80px] w-[80px] place-items-center rounded-full bg-panel text-center">
                  <div>
                    <div className="text-3xl leading-none font-semibold tabular-nums">{c.score_total.toFixed(0)}</div>
                    <div className="mt-1 text-[11px] text-muted">of 100</div>
                  </div>
                </div>
              </div>
              <div className="min-w-0 flex-1">
                <p className="text-sm leading-relaxed break-words">{c.explanation}</p>
                <p className="mt-2 text-xs text-muted">
                  Confidence {(c.confidence * 100).toFixed(0)}%{c.confidence < 0.5 && " — low: check the resume yourself"}
                </p>
              </div>
            </div>
            <div className="mt-6 grid gap-4 sm:grid-cols-2">
              {SIGNALS.map((s) => {
                const v = c.breakdown[s.key];
                return (
                  <div key={s.key} title={s.help}>
                    <div className="mb-1 flex justify-between text-sm">
                      <span>
                        {s.label} <span className="text-xs text-muted">{s.weight}</span>
                      </span>
                      <span className="tabular-nums">{v === null ? <span className="text-xs text-muted">didn&apos;t run</span> : v.toFixed(0)}</span>
                    </div>
                    <ScoreBar value={v ?? 0} />
                  </div>
                );
              })}
            </div>
          </Card>

          {c.flags.length > 0 && (
            <Card title="Flags">
              <ul className="space-y-3 text-sm">
                {c.flags.map((f) => {
                  const t = FLAG_TEXT[f];
                  return (
                    <li key={f} className="flex gap-3">
                      <Badge tone={t?.tone}>{t?.label ?? f}</Badge>
                      <span className="text-muted">{t?.help}</span>
                    </li>
                  );
                })}
              </ul>
              {c.injection_findings.length > 0 && (
                <div className="mt-4 rounded-md bg-bad-soft p-3 text-sm">
                  <div className="font-medium text-bad">Removed before scoring</div>
                  <ul className="mt-1 space-y-1 text-bad/90">
                    {c.injection_findings.map((f, i) => (
                      <li key={i}>
                        <span className="font-mono text-xs">{f.kind}</span> — {f.detail}
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </Card>
          )}

          <Card title="Skills">
            {[{ title: "Must-have", list: required }, { title: "Nice to have", list: optional }].map(
              (g) =>
                g.list.length > 0 && (
                  <div key={g.title} className="mb-5 last:mb-0">
                    <div className="mb-2 text-xs font-medium tracking-wide text-muted uppercase">{g.title}</div>
                    <ul className="divide-y divide-line">
                      {g.list.map((m) => (
                        <li key={m.skill} className="flex min-w-0 gap-3 py-2 text-sm">
                          <span className="w-36 shrink-0 font-medium">{m.skill}</span>
                          <span className="w-28 shrink-0">
                            {!m.found ? (
                              <Badge tone="bad">Missing</Badge>
                            ) : m.in_context ? (
                              <Badge tone="good">Used in work</Badge>
                            ) : (
                              <Badge tone="warn" >Only listed</Badge>
                            )}
                          </span>
                          {m.evidence && <span className="min-w-0 truncate text-muted" title={m.evidence}>{m.evidence.replace(/^[-•*]\s*/, "")}</span>}
                        </li>
                      ))}
                    </ul>
                  </div>
                ),
            )}
          </Card>

          {c.evidence.length > 0 && (
            <Card title="AI judge evidence">
              <ul className="space-y-3 text-sm">
                {c.evidence.map((e, i) => (
                  <li key={i} className="flex gap-3">
                    <Badge tone={e.verified ? "good" : "bad"}>{e.verified ? "Verified" : "Not in resume"}</Badge>
                    <div>
                      <span className="text-xs text-muted capitalize">{e.dimension.replace("_", " ")}</span>
                      <blockquote className={e.verified ? "" : "text-muted line-through"}>“{e.quote}”</blockquote>
                    </div>
                  </li>
                ))}
              </ul>
            </Card>
          )}

          <Card title="Resume as scored">
            {hidden.length > 0 && (
              <p className="mb-3 text-xs text-muted">Hidden from every scorer: {hidden.join(", ")}.</p>
            )}
            <pre className="max-h-[32rem] overflow-auto rounded-md bg-canvas p-4 font-mono text-xs leading-relaxed whitespace-pre-wrap">
              {c.redacted_text}
            </pre>
          </Card>
        </div>

        <div className="space-y-6">
          {can(me?.role, "stage") && <Decision c={c} onChanged={reload} />}
          <Card title="Details">
            <dl className="space-y-2 text-sm">
              <div className="flex justify-between">
                <dt className="text-muted">Relevant experience</dt>
                <dd>{c.years_experience} years</dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-muted">Model</dt>
                <dd className="font-mono text-xs">{c.model_version ?? "rules only"}</dd>
              </div>
              {c.prompt_version && (
                <div className="flex justify-between">
                  <dt className="text-muted">Prompt</dt>
                  <dd className="font-mono text-xs">{c.prompt_version}</dd>
                </div>
              )}
            </dl>
            {can(me?.role, "stage") && (
              <div className="mt-4 border-t border-line pt-4">
                {REVEALED.includes(c.stage) ? (
                  <a href={`/api/v1/candidates/${c.id}/file`} className="text-sm font-medium text-accent hover:underline">
                    Download original resume
                  </a>
                ) : (
                  <p className="text-xs text-muted">The original file and name unlock once the candidate is shortlisted.</p>
                )}
              </div>
            )}
            {can(me?.role, "erase") && (
              <div className="mt-4 border-t border-line pt-4">
                <Button variant="danger" onClick={erase} className="w-full">
                  Erase candidate data
                </Button>
                <div className="mt-2">
                  <ErrorNote error={eraseError} />
                </div>
              </div>
            )}
          </Card>
        </div>
      </div>
    </div>
  );
}
