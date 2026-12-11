# 0007. Uploads go through the API, not presigned URLs

Status: accepted · Date: 2026-12-10 · Code: `api/routers/batches.py`, `storage.py`

## Context
The plan was presigned S3 URLs so file bytes skip the API. That means files land in
storage before anything has checked them, and the client chooses when and what to upload.

## Decision
Uploads stream through the web app's proxy to the API. The API enforces per-file and total
size caps while streaming, checks type by magic bytes, and stores under server-generated
keys. The object store is never reachable from the browser.

## Consequences
- Nothing unvalidated is stored, and there are no client-controlled keys or orphaned
  uploads to clean up.
- API bandwidth carries the files. Resumes are small (the cap is per file and per upload); if it becomes the
  limit, presigned uploads into a quarantine bucket plus a validation step are the
  next design.

## Alternatives considered
- **Presigned uploads:** better for very large volumes, more moving parts.
