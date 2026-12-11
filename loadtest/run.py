"""Load test: one 500-resume batch, then concurrent reads of the ranking.

Starts its own throwaway API (fresh SQLite DB, tasks run in-process), so it measures a
single box: one API process doing the scoring itself. In the compose/Kubernetes setup
scoring runs in separate workers on Postgres, so these numbers are a floor, not a ceiling.

    python loadtest/run.py [--resumes 500] [--clients 32] [--seconds 20]
"""

from __future__ import annotations

import argparse
import asyncio
import io
import json
import random
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "eval"))
from generate_dataset import JOBS, PLAN, make_resume  # noqa: E402

PORT = 8200
BASE = f"http://127.0.0.1:{PORT}/api/v1"
RECRUITER = "e2e-recruiter@talentlens.test"
PASSWORD = "e2e-password-not-secret"  # noqa: S105 - throwaway test server


def pct(values: list[float], p: float) -> float:
    values = sorted(values)
    return values[min(len(values) - 1, int(round(p / 100 * (len(values) - 1))))]


def build_zip(n: int) -> bytes:
    rng = random.Random(7)
    job = JOBS["backend_engineer"]
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for i in range(n):
            archetype, _ = PLAN[i % len(PLAN)]
            text = make_resume(rng, job, archetype) + f"\nReference: LT-{i:05d}\n"  # unique
            z.writestr(f"resume_{i:04d}.txt", text)
    return buf.getvalue()


async def read_load(token: str, job_id: str, ids: list[str], clients: int, seconds: float) -> dict:
    latencies: dict[str, list[float]] = {"ranking": [], "candidate": []}
    errors = 0
    failures: dict[str, int] = {}
    stop = time.perf_counter() + seconds
    headers = {"Authorization": f"Bearer {token}"}

    async def client_loop(seed: int) -> None:
        nonlocal errors
        rng = random.Random(seed)
        async with httpx.AsyncClient(base_url=BASE, headers=headers, timeout=30) as c:
            while time.perf_counter() < stop:
                if rng.random() < 0.8:
                    kind, url = (
                        "ranking",
                        f"/jobs/{job_id}/candidates?limit=50&offset={rng.choice([0, 50, 100])}",
                    )
                else:
                    kind, url = "candidate", f"/candidates/{rng.choice(ids)}"
                t = time.perf_counter()
                r = await c.get(url)
                latencies[kind].append(time.perf_counter() - t)
                if r.status_code != 200:
                    errors += 1
                    key = f"{r.status_code} {r.text[:80]}"
                    failures[key] = failures.get(key, 0) + 1

    started = time.perf_counter()
    await asyncio.gather(*(client_loop(i) for i in range(clients)))
    elapsed = time.perf_counter() - started
    total = sum(len(v) for v in latencies.values())
    return {
        "clients": clients,
        "seconds": round(elapsed, 1),
        "requests": total,
        "rps": round(total / elapsed, 1),
        "error_rate": round(errors / max(total, 1), 4),
        "failures": failures,
        **{
            kind: {
                "count": len(v),
                "p50_ms": round(pct(v, 50) * 1000, 1),
                "p95_ms": round(pct(v, 95) * 1000, 1),
                "p99_ms": round(pct(v, 99) * 1000, 1),
            }
            for kind, v in latencies.items()
            if v
        },
    }


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--resumes", type=int, default=500)
    ap.add_argument("--clients", type=int, default=32)
    ap.add_argument("--seconds", type=float, default=20)
    args = ap.parse_args()

    server = subprocess.Popen(
        [sys.executable, "scripts/e2e_server.py", "--port", str(PORT)],
        cwd=ROOT / "backend",
    )
    try:
        for _ in range(120):
            try:
                if httpx.get(f"http://127.0.0.1:{PORT}/healthz").status_code == 200:
                    break
            except httpx.HTTPError:
                time.sleep(0.5)
        c = httpx.Client(base_url=BASE, timeout=1800)
        token = c.post("/auth/login", data={"username": RECRUITER, "password": PASSWORD}).json()[
            "access_token"
        ]
        c.headers["Authorization"] = f"Bearer {token}"
        jd = JOBS["backend_engineer"]["jd"]
        job = c.post("/jobs", json={"title": "Backend Engineer", "description": jd}).json()
        spec = job["spec"]
        c.put(
            f"/jobs/{job['id']}/spec",
            json={k: spec[k] for k in ("must_have", "nice_to_have", "min_years")},
        ).raise_for_status()

        archive = build_zip(args.resumes)
        t = time.perf_counter()
        r = c.post(
            f"/jobs/{job['id']}/batches",
            files=[("files", ("resumes.zip", archive, "application/zip"))],
        )
        r.raise_for_status()
        batch_s = time.perf_counter() - t
        batch = c.get(f"/batches/{r.json()['id']}").json()
        assert batch["status"] == "done" and batch["scored"] == args.resumes, batch

        ids: list[str] = []
        for off in range(0, args.resumes, 100):
            page = c.get(f"/jobs/{job['id']}/candidates?limit=100&offset={off}").json()
            ids += [x["id"] for x in page["items"]]

        reads = asyncio.run(read_load(token, job["id"], ids, args.clients, args.seconds))
        report = {
            "batch": {
                "resumes": args.resumes,
                "zip_kb": round(len(archive) / 1024),
                "seconds": round(batch_s, 1),
                "ms_per_resume": round(batch_s / args.resumes * 1000, 1),
                "target_seconds": 600,
                "passed": batch_s < 600,
            },
            "reads": reads,
            "setup": "1 API process, scoring in-process, SQLite, no AI judge",
        }
        out = ROOT / "loadtest" / "reports"
        out.mkdir(exist_ok=True)
        (out / "loadtest.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
        print(json.dumps(report, indent=2))
    finally:
        server.terminate()
        server.wait(timeout=10)


if __name__ == "__main__":
    main()
