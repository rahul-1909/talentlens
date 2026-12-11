"use client";

import { useState } from "react";
import { useApi } from "@/lib/api";
import type { AuditEntry, Page } from "@/lib/types";
import { Card, Empty, ErrorNote, formatDate, inputClass, PageHeader } from "@/components/ui";

const PAGE = 50;
const ACTIONS = [
  "auth.login",
  "user.created",
  "user.deactivated",
  "job.created",
  "job.spec_confirmed",
  "batch.uploaded",
  "batch.scored",
  "candidate.viewed",
  "candidate.stage_changed",
  "candidate.file_downloaded",
  "candidate.erased",
];

function describe(e: AuditEntry): string {
  const d = e.detail as Record<string, string | number | string[]>;
  switch (e.action) {
    case "candidate.stage_changed":
      return `${d.from_stage} → ${d.to_stage} (system said ${String(d.system_recommendation).replace("_", " ")})`;
    case "batch.scored":
      return `${d.scored} scored, ${d.duplicates} duplicates, ${d.rejected_files} rejected`;
    case "batch.uploaded":
      return `${d.files} file(s)`;
    case "job.spec_confirmed":
      return `must-have: ${(d.must_have as string[]).join(", ")}`;
    case "candidate.erased":
      return `reason: ${d.reason}`;
    case "user.created":
      return `role: ${d.role}`;
    default:
      return "";
  }
}

export default function AuditPage() {
  const [action, setAction] = useState("");
  const [offset, setOffset] = useState(0);
  const qs = new URLSearchParams({ limit: String(PAGE), offset: String(offset) });
  if (action) qs.set("action", action);
  const { data, error, loading } = useApi<Page<AuditEntry>>(`/audit?${qs}`);

  return (
    <div>
      <PageHeader
        title="Audit log"
        description="Every action on candidate data, who took it and when. Entries can't be edited or deleted."
        actions={
        <select
          value={action}
          onChange={(e) => {
            setAction(e.target.value);
            setOffset(0);
          }}
          className={inputClass + " w-56 bg-panel"}
          aria-label="Filter by action"
        >
          <option value="">All actions</option>
          {ACTIONS.map((a) => (
            <option key={a} value={a}>
              {a}
            </option>
          ))}
        </select>
        }
      />
      <ErrorNote error={error} />
      <Card>
        {loading && !data ? (
          <Empty>Loading…</Empty>
        ) : !data?.items.length ? (
          <Empty>No entries.</Empty>
        ) : (
          <>
            <div className="overflow-x-auto"><table className="w-full min-w-[760px] text-sm">
              <thead>
                <tr className="border-b border-line text-left text-xs text-muted">
                  <th className="py-2 pr-4 font-medium">When</th>
                  <th className="py-2 pr-4 font-medium">Action</th>
                  <th className="py-2 pr-4 font-medium">Details</th>
                  <th className="py-2 pr-4 font-medium">Actor</th>
                  <th className="py-2 pr-4 font-medium">Request</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-line">
                {data.items.map((e) => (
                  <tr key={e.id}>
                    <td className="py-2.5 pr-4 whitespace-nowrap text-muted">{formatDate(e.at)}</td>
                    <td className="py-2.5 pr-4 font-mono text-xs">{e.action}</td>
                    <td className="py-2.5 pr-4">{describe(e)}</td>
                    <td className="py-2.5 pr-4 font-mono text-xs text-muted">{e.actor_id?.slice(0, 8) ?? "system"}</td>
                    <td className="py-2.5 pr-4 font-mono text-xs text-muted">{e.request_id?.slice(0, 8) ?? ""}</td>
                  </tr>
                ))}
              </tbody>
            </table></div>
            <div className="mt-4 flex items-center justify-between text-sm text-muted">
              <span>{data.total} entries</span>
              <div className="flex gap-2">
                <button disabled={offset === 0} onClick={() => setOffset(offset - PAGE)} className="rounded px-2 py-1 hover:bg-canvas disabled:opacity-40">
                  Newer
                </button>
                <button disabled={offset + PAGE >= data.total} onClick={() => setOffset(offset + PAGE)} className="rounded px-2 py-1 hover:bg-canvas disabled:opacity-40">
                  Older
                </button>
              </div>
            </div>
          </>
        )}
      </Card>
    </div>
  );
}
