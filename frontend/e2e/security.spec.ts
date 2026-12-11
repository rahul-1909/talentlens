import { expect, test } from "@playwright/test";

// The login limit is per account and per client IP. A client that rotates fake addresses
// at the front of X-Forwarded-For must still be counted by the address the proxy appended.
test("per-IP login limit can't be dodged by spoofing X-Forwarded-For", async ({ request, baseURL }) => {
  const realClient = "203.0.113.7"; // what our TLS proxy appends (TEST-NET-3, not routable)
  const statuses: number[] = [];
  for (let i = 0; i < 11; i++) {
    const r = await request.post("/api/auth/login", {
      headers: { origin: baseURL!, "x-forwarded-for": `198.51.100.${i}, ${realClient}` },
      data: { email: `nobody-${i}@talentlens.test`, password: "wrong-password-123" },
    });
    statuses.push(r.status());
  }
  expect(statuses.slice(0, 10).every((s) => s === 401)).toBe(true);
  expect(statuses[10]).toBe(429);
});
