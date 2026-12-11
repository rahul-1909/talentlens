# 0005. Tokens never reach browser JavaScript

Status: accepted · Date: 2026-12-10 · Code: `frontend/app/api/`, `frontend/lib/session.ts`, `frontend/proxy.ts`

## Context
A single-page app that keeps JWTs in `localStorage` hands them to any script that runs on
the page, including injected ones.

## Decision
The Next.js server is a backend-for-frontend. It keeps the access token and refresh token
in httpOnly, Secure, SameSite=Strict cookies (the refresh cookie scoped to `/api`), adds
the bearer token when proxying to the API, and refreshes transparently. State-changing
requests also need a same-origin `Origin` and a custom header. Pages get a fresh CSP nonce
per request with `'strict-dynamic'`.

## Consequences
- Script injection can't steal a session token, and injected inline scripts and handlers
  don't run.
- Every page renders per request (a nonce can't be baked into static HTML). Fine for an
  authenticated app.
- The proxy is security-critical code: it validates path segments and allow-lists headers
  in both directions.

## Alternatives considered
- **Tokens in localStorage:** simplest, and the most exposed.
- **Server sessions in Redis:** also good; the BFF keeps the API stateless and usable by
  other clients with plain bearer tokens.
