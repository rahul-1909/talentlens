"use client";

import { useState } from "react";
import { api, ApiError, useApi } from "@/lib/api";
import type { Role, User } from "@/lib/types";
import { Avatar, Badge, Button, Card, Empty, ErrorNote, Field, inputClass, PageHeader } from "@/components/ui";
import { useMe } from "../shell";

const ROLES: { value: Role; label: string; help: string }[] = [
  { value: "recruiter", label: "Recruiter", help: "Creates jobs, uploads resumes, moves candidates" },
  { value: "hiring_manager", label: "Hiring manager", help: "Reviews rankings and moves candidates" },
  { value: "viewer", label: "Auditor", help: "Read-only, plus the audit log" },
  { value: "admin", label: "Admin", help: "Everything, including team and erasure" },
];

export default function UsersPage() {
  const me = useMe();
  const { data: users, error, reload } = useApi<User[]>("/users");
  const [formError, setFormError] = useState<ApiError | null>(null);
  const [busy, setBusy] = useState(false);

  async function add(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const formEl = e.currentTarget;
    const f = new FormData(formEl);
    setBusy(true);
    setFormError(null);
    try {
      await api("/users", {
        method: "POST",
        body: JSON.stringify({ email: f.get("email"), password: f.get("password"), role: f.get("role") }),
      });
      formEl.reset();
      reload();
    } catch (err) {
      setFormError(err as ApiError);
    } finally {
      setBusy(false);
    }
  }

  async function deactivate(u: User) {
    if (!confirm(`Deactivate ${u.email}? They are signed out everywhere immediately.`)) return;
    try {
      await api(`/users/${u.id}/deactivate`, { method: "POST" });
      reload();
    } catch (err) {
      setFormError(err as ApiError);
    }
  }

  return (
    <div className="space-y-6">
      <PageHeader title="Team" description="Who can see and act on candidates in your organisation." />
      <ErrorNote error={error} />
      <Card>
        {!users ? (
          <Empty>Loading…</Empty>
        ) : (
          <ul className="-my-2 divide-y divide-line-2">
            {users.map((u) => (
              <li key={u.id} className="flex items-center gap-3 py-3 text-sm">
                <Avatar email={u.email} />
                <span className="min-w-0 flex-1">
                  <span className="block truncate font-medium">{u.email}</span>
                  {u.id === me?.id && <span className="text-xs text-muted">You</span>}
                </span>
                <Badge>{ROLES.find((r) => r.value === u.role)?.label ?? u.role}</Badge>
                {u.is_active ? (
                  u.id !== me?.id && (
                    <Button variant="ghost" onClick={() => deactivate(u)}>
                      Deactivate
                    </Button>
                  )
                ) : (
                  <Badge tone="bad">Deactivated</Badge>
                )}
              </li>
            ))}
          </ul>
        )}
      </Card>
      <Card title="Add a teammate">
        <form onSubmit={add} className="grid gap-4 md:grid-cols-3">
          <Field label="E-mail">
            <input name="email" type="email" required className={inputClass} autoComplete="off" />
          </Field>
          <Field label="Temporary password" hint="At least 12 characters. Share it securely.">
            <input name="password" type="password" required minLength={12} className={inputClass} autoComplete="new-password" />
          </Field>
          <Field label="Role">
            <select name="role" className={inputClass} defaultValue="recruiter">
              {ROLES.map((r) => (
                <option key={r.value} value={r.value} title={r.help}>
                  {r.label}
                </option>
              ))}
            </select>
          </Field>
          <div className="md:col-span-3">
            <ErrorNote error={formError} />
            <Button type="submit" disabled={busy} className="mt-2">
              {busy ? "Adding…" : "Add teammate"}
            </Button>
          </div>
        </form>
      </Card>
    </div>
  );
}
