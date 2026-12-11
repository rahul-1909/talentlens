"""Command-line screening: `talentlens screen --jd jd.txt --resumes ./folder_or.zip`."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from talentlens.config import get_settings
from talentlens.core.jd import parse_job_description
from talentlens.core.parsing import expand_upload
from talentlens.core.pipeline import Screener
from talentlens.llm.gateway import build_gateway
from talentlens.observability.logging import configure_logging


def _load(paths: list[Path]) -> tuple[list, list[str]]:
    docs, errors = [], []
    files = [f for p in paths for f in (sorted(p.iterdir()) if p.is_dir() else [p]) if f.is_file()]
    for f in files:
        d, e = expand_upload(f.name, f.read_bytes())
        docs += d
        errors += e
    return docs, errors


def cmd_screen(args: argparse.Namespace) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    jd_text = Path(args.jd).read_text(encoding="utf-8")
    job = parse_job_description(args.title or Path(args.jd).stem, jd_text)
    print(
        f"Job: {job.title}\n  must-have: {', '.join(job.must_have) or '-'}\n"
        f"  nice-to-have: {', '.join(job.nice_to_have) or '-'}\n  min years: {job.min_years:g}\n"
    )

    docs, errors = _load([Path(p) for p in args.resumes])
    for e in errors:
        print(f"  skipped: {e}", file=sys.stderr)
    gateway = build_gateway(settings)
    results = Screener(settings=settings, gateway=gateway).screen(job, docs)

    print(f"{'#':>3}  {'score':>5}  {'conf':>4}  {'recommendation':<14} {'file':<28} flags")
    for i, c in enumerate(results, 1):
        flags = ",".join(f.value for f in c.flags)
        print(
            f"{i:>3}  {c.total:>5.1f}  {c.confidence:>4.2f}  {c.recommendation:<14} "
            f"{c.source_name[:28]:<28} {flags}"
        )
    if args.explain:
        for c in results[: args.explain]:
            print(f"\n[{c.source_name}] {c.explanation}")
    if gateway:
        st = gateway.stats
        print(
            f"\nLLM: {st.calls} calls, {st.cache_hits} cache hits, "
            f"{st.input_tokens + st.output_tokens} tokens, ${st.cost_usd:.4f}"
        )
    if args.out:
        Path(args.out).write_text(
            json.dumps(
                {"job": job.model_dump(), "results": [r.model_dump(mode="json") for r in results]},
                indent=2,
            ),
            encoding="utf-8",
        )
        print(f"\nWrote {args.out}")
    return 0


def cmd_create_org(args: argparse.Namespace) -> int:
    """Bootstrap an organisation and its first admin. The password is read from
    TL_BOOTSTRAP_PASSWORD or prompted for; it is never a command-line argument (shell
    history, process lists)."""
    import getpass
    import os

    from talentlens.db.models import Organization, Role, User
    from talentlens.db.session import get_sessionmaker
    from talentlens.security.auth import hash_password

    password = os.environ.get("TL_BOOTSTRAP_PASSWORD") or getpass.getpass("Admin password: ")
    with get_sessionmaker()() as session:
        org = Organization(name=args.name, retention_days=args.retention_days)
        session.add(org)
        session.flush()
        session.add(
            User(
                org_id=org.id,
                email=args.admin_email.strip().lower(),
                password_hash=hash_password(password),
                role=Role.ADMIN,
            )
        )
        session.commit()
        print(f"Created organisation {org.id} with admin {args.admin_email}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="talentlens")
    sub = parser.add_subparsers(dest="command", required=True)
    s = sub.add_parser("screen", help="rank resumes against a job description")
    s.add_argument("--jd", required=True, help="job description text file")
    s.add_argument("--title", help="job title (defaults to the JD file name)")
    s.add_argument("--resumes", nargs="+", required=True, help="files, folders or ZIPs")
    s.add_argument("--explain", type=int, default=3, help="print explanations for top N")
    s.add_argument("--out", help="write full JSON results here")
    s.set_defaults(func=cmd_screen)
    o = sub.add_parser("create-org", help="create an organisation and its first admin")
    o.add_argument("--name", required=True)
    o.add_argument("--admin-email", required=True)
    o.add_argument("--retention-days", type=int, default=180)
    o.set_defaults(func=cmd_create_org)
    args = parser.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
