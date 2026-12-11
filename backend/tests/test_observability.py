"""Tracing and log correlation: spans exist, carry no personal data, and one request ID
follows an upload from the API into the worker."""

import pytest

pytest.importorskip("fastapi")
pytest.importorskip("opentelemetry.sdk")

from opentelemetry import trace  # noqa: E402
from opentelemetry.sdk.trace import TracerProvider  # noqa: E402
from opentelemetry.sdk.trace.export import SimpleSpanProcessor  # noqa: E402
from opentelemetry.sdk.trace.export.in_memory_span_exporter import (  # noqa: E402
    InMemorySpanExporter,
)
from test_api import JD, STRONG, Role, auth, client, fresh_db, make_org, ready_job, upload  # noqa: E402,F401

from talentlens.core.jd import parse_job_description  # noqa: E402
from talentlens.core.parsing import Document, content_hash  # noqa: E402
from talentlens.core.pipeline import Screener  # noqa: E402
from talentlens.llm.gateway import LLMGateway  # noqa: E402
from talentlens.llm.providers import FakeProvider  # noqa: E402
from talentlens.llm.schemas import RubricDimension, RubricResult  # noqa: E402
from talentlens.observability.tracing import span  # noqa: E402

_exporter = InMemorySpanExporter()


@pytest.fixture(scope="module", autouse=True)
def tracer():
    provider = TracerProvider()
    provider.add_span_processor(SimpleSpanProcessor(_exporter))
    trace.set_tracer_provider(provider)
    yield


def rubric(user: str, schema):
    dims = [
        RubricDimension(
            name=n, score=8, evidence_quotes=["Built REST APIs in Python"], reasoning="ok"
        )
        for n in ("technical_depth", "impact", "role_relevance")
    ]
    return RubricResult(dimensions=dims, summary="Strong")


def test_llm_and_batch_spans_carry_no_personal_data():
    _exporter.clear()
    gateway = LLMGateway(provider=FakeProvider(rubric), model="claude-opus-5-5")
    doc = Document("jordan_rivers.txt", STRONG, content_hash(STRONG.encode()))
    with span("batch.score", **{"batch.resumes": 1}):
        Screener(gateway=gateway).screen(parse_job_description("Backend", JD), [doc])

    spans = {s.name: s for s in _exporter.get_finished_spans()}
    assert {"batch.score", "llm.generate"} <= set(spans)
    assert spans["llm.generate"].attributes["llm.model"] == "claude-opus-5-5"
    dump = str([(s.name, dict(s.attributes or {})) for s in spans.values()])
    for pii in ("Jordan", "jordan", "example.com", "415"):
        assert pii not in dump


def test_one_request_id_links_upload_and_scoring(client):  # noqa: F811 - pytest fixture
    users = make_org()
    rec = auth(client, users[Role.RECRUITER])
    job_id = ready_job(client, rec)
    r = upload(client, rec, job_id, {"a.txt": STRONG.encode()})
    rid = r.headers["x-request-id"]
    admin = auth(client, users[Role.ADMIN])
    log = client.get("/api/v1/audit?limit=50", headers=admin).json()["items"]
    by_action = {e["action"]: e for e in log}
    assert by_action["batch.uploaded"]["request_id"] == rid
    assert by_action["batch.scored"]["request_id"] == rid  # written by the worker
