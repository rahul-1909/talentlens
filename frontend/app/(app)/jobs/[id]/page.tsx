"use client";

import { useParams } from "next/navigation";
import { useState } from "react";
import { useApi } from "@/lib/api";
import { can, type Job } from "@/lib/types";
import { Badge, Empty, ErrorNote, formatDate, PageHeader } from "@/components/ui";
import { useMe } from "../../shell";
import { Ranking } from "./ranking";
import { SpecEditor } from "./spec-editor";
import { Upload } from "./upload";

export default function JobPage() {
  const { id } = useParams<{ id: string }>();
  const me = useMe();
  const { data: job, error, setData } = useApi<Job>(`/jobs/${id}`);
  const [version, setVersion] = useState(0);

  if (error) return <ErrorNote error={error} />;
  if (!job) return <Empty>Loading…</Empty>;

  return (
    <div className="space-y-6">
      <PageHeader
        title={job.title}
        back={{ href: "/jobs", label: "Jobs" }}
        meta={job.spec_confirmed ? <Badge tone="good">Accepting resumes</Badge> : <Badge tone="warn">Setup</Badge>}
        description={`Opened ${formatDate(job.created_at)}`}
      />
      <SpecEditor key={String(job.spec_confirmed)} job={job} editable={can(me?.role, "writeJobs")} onSaved={setData} />
      {can(me?.role, "upload") && <Upload jobId={job.id} enabled={job.spec_confirmed} onScored={() => setVersion((v) => v + 1)} />}
      <Ranking jobId={job.id} version={version} />
    </div>
  );
}
