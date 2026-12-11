"use client";

import { useRef, useState } from "react";
import { api, ApiError, useApi } from "@/lib/api";
import type { Batch } from "@/lib/types";
import { Badge, Button, Card, ErrorNote, cx, formatDate } from "@/components/ui";
import { UploadCloud } from "@/components/icons";

const ACCEPT = ".pdf,.docx,.txt,.zip";
const MAX_FILES = 200;
// Serverless hosts cap request bodies (Vercel: 4.5 MB), so a large selection is sent as
// several uploads. Each becomes its own batch; duplicates are still caught across them.
const CHUNK_BYTES = 4 * 1024 * 1024;

function chunk(files: File[]): File[][] {
  const out: File[][] = [];
  let cur: File[] = [];
  let size = 0;
  for (const f of files) {
    if (cur.length && size + f.size > CHUNK_BYTES) {
      out.push(cur);
      cur = [];
      size = 0;
    }
    cur.push(f);
    size += f.size;
  }
  if (cur.length) out.push(cur);
  return out;
}

function BatchRow({ b }: { b: Batch }) {
  const running = b.status === "queued" || b.status === "processing";
  return (
    <li className="flex flex-wrap items-center gap-x-4 gap-y-1 py-2.5 text-sm">
      <span className="w-40 text-muted">{formatDate(b.created_at)}</span>
      {running ? (
        <Badge tone="accent">{b.status === "queued" ? "Queued" : "Scoring…"}</Badge>
      ) : b.status === "failed" ? (
        <Badge tone="bad">Failed</Badge>
      ) : (
        <Badge tone="good">Done</Badge>
      )}
      {b.status === "done" && (
        <span>
          {b.scored} scored
          {b.duplicates > 0 && <span className="text-muted"> · {b.duplicates} duplicate{b.duplicates > 1 ? "s" : ""} skipped</span>}
          {b.errors.length > 0 && <span className="text-warn"> · {b.errors.length} file{b.errors.length > 1 ? "s" : ""} rejected</span>}
          {b.llm_cost_usd > 0 && <span className="text-muted"> · AI cost ${b.llm_cost_usd.toFixed(3)}</span>}
        </span>
      )}
      {b.errors.length > 0 && (
        <details className="w-full text-xs text-muted">
          <summary className="cursor-pointer">Why files were rejected</summary>
          <ul className="mt-1 list-disc pl-5">
            {b.errors.map((e, i) => (
              <li key={i}>{e}</li>
            ))}
          </ul>
        </details>
      )}
    </li>
  );
}

export function Upload({ jobId, enabled, onScored }: { jobId: string; enabled: boolean; onScored: () => void }) {
  const input = useRef<HTMLInputElement>(null);
  const [files, setFiles] = useState<File[]>([]);
  const [drag, setDrag] = useState(false);
  const [busy, setBusy] = useState<string | false>(false);
  const [error, setError] = useState<ApiError | null>(null);
  const wasRunning = useRef(false);
  const batches = useApi<Batch[]>(`/jobs/${jobId}/batches`, (bs) => {
    const running = bs.some((b) => b.status === "queued" || b.status === "processing");
    if (wasRunning.current && !running) onScored();
    wasRunning.current = running;
    return running;
  });

  function add(list: FileList | null) {
    if (!list) return;
    setFiles((prev) => [...prev, ...Array.from(list)].slice(0, MAX_FILES));
  }

  async function send() {
    setError(null);
    const tooBig = files.filter((f) => f.size > CHUNK_BYTES);
    if (tooBig.length) {
      setError(new ApiError(413, `${tooBig.map((f) => f.name).join(", ")}: files over 4 MB can't be uploaded. Split the ZIP or upload PDFs directly.`));
      return;
    }
    const parts = chunk(files);
    try {
      for (const [i, part] of parts.entries()) {
        setBusy(parts.length > 1 ? `Uploading ${i + 1} of ${parts.length}…` : "Uploading…");
        const form = new FormData();
        for (const f of part) form.append("files", f, f.name);
        await api<Batch>(`/jobs/${jobId}/batches`, { method: "POST", body: form });
      }
      setFiles([]);
      wasRunning.current = true;
      batches.reload();
      onScored();
    } catch (e) {
      setError(e as ApiError);
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card title="Resumes">
      {enabled ? (
        <>
          <div
            onDragOver={(e) => {
              e.preventDefault();
              setDrag(true);
            }}
            onDragLeave={() => setDrag(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDrag(false);
              add(e.dataTransfer.files);
            }}
            className={cx(
              "flex flex-col items-center justify-center rounded-xl border-2 border-dashed px-6 py-9 text-center transition-colors",
              drag ? "border-accent bg-accent-soft" : "border-line bg-canvas/50 hover:border-accent/40",
            )}
          >
            <span className="mb-3 flex h-10 w-10 items-center justify-center rounded-full bg-accent-soft text-accent">
              <UploadCloud className="h-5 w-5" />
            </span>
            <p className="text-sm">
              Drop resumes here or{" "}
              <button type="button" className="font-medium text-accent hover:underline" onClick={() => input.current?.click()}>
                choose files
              </button>
            </p>
            <p className="mt-1 text-xs text-muted">PDF, DOCX, TXT or a ZIP of them · up to {MAX_FILES} files per upload</p>
            <input ref={input} type="file" multiple accept={ACCEPT} className="hidden" onChange={(e) => add(e.target.files)} />
          </div>
          {files.length > 0 && (
            <div className="mt-4 flex items-center justify-between gap-4">
              <span className="text-sm text-muted">
                {files.length} file{files.length > 1 ? "s" : ""} ready ·{" "}
                {(files.reduce((n, f) => n + f.size, 0) / 1024 / 1024).toFixed(1)} MB
              </span>
              <div className="flex gap-2">
                <Button variant="ghost" onClick={() => setFiles([])}>
                  Clear
                </Button>
                <Button onClick={send} disabled={!!busy}>
                  {busy || "Upload and score"}
                </Button>
              </div>
            </div>
          )}
          <div className="mt-3">
            <ErrorNote error={error} />
          </div>
        </>
      ) : (
        <p className="text-sm text-muted">Confirm the requirements above to start uploading resumes.</p>
      )}
      {!!batches.data?.length && (
        <ul className="mt-4 divide-y divide-line border-t border-line">
          {batches.data.slice(0, 5).map((b) => (
            <BatchRow key={b.id} b={b} />
          ))}
        </ul>
      )}
    </Card>
  );
}
