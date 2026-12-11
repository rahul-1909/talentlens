"use client";

import Link from "next/link";
import { useState } from "react";
import { useApi } from "@/lib/api";
import type { CandidateSummary, Page } from "@/lib/types";
import { Badge, Card, Empty, ErrorNote, FlagBadges, RECOMMENDATION, STAGE_LABEL, ScoreBar, cx } from "@/components/ui";

const PAGE = 25;
const FILTERS = [
  { key: "", label: "All" },
  { key: "shortlist", label: "Shortlist" },
  { key: "review", label: "Review" },
  { key: "not_a_match", label: "Not a match" },
];

export function Ranking({ jobId, version }: { jobId: string; version: number }) {
  const [rec, setRec] = useState("");
  const [offset, setOffset] = useState(0);
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
  if (rec) qs.set("recommendation", rec);
  const { data, error, loading } = useApi<Page<CandidateSummary>>(`/jobs/${jobId}/candidates?${qs}&v=${version}`);

  return (
    <Card
      title="Ranking"
      action={
        <div className="flex gap-1 text-sm" role="tablist">
          {FILTERS.map((f) => (
            <button
              key={f.key}
              role="tab"
              aria-selected={rec === f.key}
              onClick={() => {
                setRec(f.key);
                setOffset(0);
              }}
              className={cx("rounded-md px-2.5 py-1", rec === f.key ? "bg-canvas font-medium" : "text-muted hover:text-ink")}
            >
              {f.label}
            </button>
          ))}
        </div>
      }
    >
      <p className="-mt-1 mb-4 text-xs text-muted">
        Names and files stay hidden until someone shortlists a candidate, so the first pass is judged on skills and experience only. Recommendations are advice: people decide.
      </p>
      <ErrorNote error={error} />
      {loading && !data ? (
        <Empty>Loading…</Empty>
      ) : !data?.items.length ? (
        <Empty>{rec ? "No candidates with this recommendation." : "No candidates yet. Upload resumes to start."}</Empty>
      ) : (
        <>
          <div className="-mx-5 overflow-x-auto px-5">
          <table className="w-full min-w-[720px] text-sm">
            <thead>
              <tr className="border-b border-line text-left text-xs text-muted">
                <th className="w-10 py-2 pr-3 font-medium">#</th>
                <th className="py-2 pr-4 font-medium">Candidate</th>
                <th className="w-44 py-2 pr-4 font-medium">Score</th>
                <th className="py-2 pr-4 font-medium">Recommendation</th>
                <th className="py-2 pr-4 font-medium">Stage</th>
                <th className="py-2 pr-4 font-medium">Flags</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-line">
              {data.items.map((c, i) => {
                const r = RECOMMENDATION[c.recommendation];
                return (
                  <tr key={c.id} className="hover:bg-canvas">
                    <td className="py-3 text-muted tabular-nums">{offset + i + 1}</td>
                    <td className="py-3 pr-4">
                      <Link href={`/candidates/${c.id}`} className="font-medium hover:text-accent">
                        {c.display_name}
                      </Link>
                      <p className="mt-0.5 line-clamp-1 max-w-md text-xs text-muted">{c.explanation}</p>
                    </td>
                    <td className="py-3 pr-6">
                      <div className="flex items-center gap-2">
                        <span className="w-9 font-semibold tabular-nums">{c.score_total.toFixed(0)}</span>
                        <ScoreBar value={c.score_total} tone={c.recommendation === "shortlist" ? "good" : "accent"} />
                      </div>
                      {c.confidence < 0.5 && <span className="text-xs text-warn">low confidence</span>}
                    </td>
                    <td className="py-3 pr-4">
                      <Badge tone={r?.tone}>{r?.label ?? c.recommendation}</Badge>
                    </td>
                    <td className="py-3 pr-4 text-muted">{STAGE_LABEL[c.stage]}</td>
                    <td className="py-3">
                      <FlagBadges flags={c.flags.filter((f) => f !== "partial_score")} />
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
          </div>
          {data.total > PAGE && (
            <div className="mt-4 flex items-center justify-between text-sm text-muted">
              <span>
                {offset + 1}–{Math.min(offset + PAGE, data.total)} of {data.total}
              </span>
              <div className="flex gap-2">
                <button disabled={offset === 0} onClick={() => setOffset(offset - PAGE)} className="rounded px-2 py-1 hover:bg-canvas disabled:opacity-40">
                  Previous
                </button>
                <button disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)} className="rounded px-2 py-1 hover:bg-canvas disabled:opacity-40">
                  Next
                </button>
              </div>
            </div>
          )}
        </>
      )}
    </Card>
  );
}
