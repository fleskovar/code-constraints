"""The solution architecture view (spec 21), beyond the order-platform case
(`tests/cases/architecture/architecture/polyglot/order-platform`): discovery
from Kubernetes, Helm and Terraform, HTTP relations matched by host, URLs that
stay unresolved, the baseline workflow, and the CLI and MCP surfaces."""

from __future__ import annotations

import json
import textwrap
from pathlib import Path

import pytest
from typer.testing import CliRunner

from code_constraints.cli.__main__ import app
from code_constraints.effects.architecture import (
    compare,
    derive_architecture,
    load_baseline,
    write_baseline,
)
from code_constraints.effects.architecture.discover import classify_image
from code_constraints.effects.architecture.render import render_svg, render_text

FILES = {
    "api/pyproject.toml": '[project]\nname = "api"\n',
    "api/app/__init__.py": "",
    "api/app/main.py": """
        import httpx
        import requests
        from fastapi import FastAPI

        app = FastAPI()


        def enqueue(job: str) -> None:
            httpx.post("http://worker/jobs", json={"job": job})


        def notify(text: str) -> None:
            requests.post("https://hooks.slack.com/services/T000", json={"text": text})


        def fetch(url: str) -> None:
            httpx.get(url)
    """,
    "worker/package.json": '{"name": "worker", "dependencies": {"express": "^4"}}',
    "worker/src/main.ts": """
        export async function ping(): Promise<void> {
          await fetch("http://api-svc/health");
        }
    """,
    "web/package.json": '{"name": "web", "dependencies": {"svelte": "^5", "vite": "^5"}}',
    "web/src/app.ts": "export const x = 1;\n",
    "charts/web/Chart.yaml": "name: web\nversion: 0.1.0\n",
    "charts/web/values.yaml": "replicaCount: 2\n",
    "charts/web/templates/deploy.yaml": "replicas: {{ .Values.replicaCount }}\n",
    "k8s/apps.yaml": """
        apiVersion: apps/v1
        kind: Deployment
        metadata: {name: api}
        spec:
          replicas: 3
          template:
            spec:
              containers: [{name: api, image: registry/api:1.0}]
        ---
        apiVersion: apps/v1
        kind: Deployment
        metadata: {name: worker}
        spec:
          replicas: 1
          template:
            spec:
              containers: [{name: worker, image: registry/worker:1.0}]
        ---
        apiVersion: autoscaling/v2
        kind: HorizontalPodAutoscaler
        metadata: {name: worker}
        spec:
          scaleTargetRef: {name: worker}
          maxReplicas: 5
        ---
        apiVersion: v1
        kind: Service
        metadata: {name: api-svc}
        spec:
          selector: {app: api}
        ---
        apiVersion: batch/v1
        kind: CronJob
        metadata: {name: nightly}
        spec:
          jobTemplate:
            spec:
              template:
                spec:
                  containers: [{name: nightly, image: registry/nightly:2}]
        ---
        apiVersion: apps/v1
        kind: StatefulSet
        metadata: {name: cache}
        spec:
          replicas: 1
          template:
            spec:
              containers: [{name: redis, image: redis:7}]
    """,
    "infra/main.tf": """
        resource "aws_db_instance" "maindb" {
          engine = "postgres"
        }
        resource "aws_sqs_queue" "jobs" {}
        resource "aws_iam_role" "ignored" {}
    """,
}


@pytest.fixture()
def repo(tmp_path: Path) -> Path:
    for rel, text in FILES.items():
        p = tmp_path / rel
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(textwrap.dedent(text).lstrip(), encoding="utf-8")
    (tmp_path / ".cdec").mkdir()
    return tmp_path


def _rel(model, source: str, target: str) -> dict:
    hits = [r for r in model.to_json()["relations"] if r["from"] == source and r["to"] == target]
    assert len(hits) == 1, (source, target, model.to_json()["relations"])
    return hits[0]


# ---------------------------------------------------------------- discovery


def test_containers_from_entry_points_and_deployment_files(repo: Path) -> None:
    model, _ = derive_architecture(repo / ".cdec")
    cs = {c["id"]: c for c in model.to_json()["containers"]}
    assert cs["api"]["kind"] == "service" and cs["api"]["technology"] == "FastAPI"
    assert cs["api"]["multiplicity"] == "N"  # replicas: 3
    assert cs["api"]["language"] == "python" and cs["api"]["path"] == "api"
    assert cs["worker"]["technology"] == "Node (Express)"
    assert cs["worker"]["multiplicity"] == "N"  # HPA maxReplicas: 5 beats replicas: 1
    assert cs["web"]["kind"] == "app" and cs["web"]["multiplicity"] == "N"  # Helm replicaCount
    assert cs["nightly"]["kind"] == "job"
    assert cs["cache"]["kind"] == "store" and cs["cache"]["technology"] == "Redis 7"
    assert cs["maindb"]["kind"] == "store" and cs["maindb"]["technology"] == "Amazon RDS"
    assert cs["jobs"]["kind"] == "topic"
    assert "ignored" not in cs
    assert {"file": "k8s/apps.yaml", "line": 0} in cs["api"]["sources"]


@pytest.mark.parametrize(("image", "expected"), [
    ("postgres:16", ("store", "sql", "PostgreSQL 16")),
    ("bitnami/kafka:3.7", ("topic", "kafka", "Kafka 3.7")),
    ("docker.io/library/redis", ("store", "cache", "Redis")),
    ("rabbitmq:3-management", ("topic", "amqp", "RabbitMQ 3")),
    ("confluentinc/cp-zookeeper:7", None),
    ("ghcr.io/acme/api:1.2", ("service", "", "ghcr.io/acme/api:1.2")),
])
def test_images_classify_into_stores_brokers_and_services(image, expected) -> None:
    assert classify_image(image) == expected


# ---------------------------------------------------------------- relations


def test_http_calls_land_on_the_container_answering_to_the_host(repo: Path) -> None:
    model, _ = derive_architecture(repo / ".cdec")
    enqueue = _rel(model, "api", "worker")
    assert enqueue["style"] == "sync" and enqueue["via"] == "/jobs"
    assert enqueue["kinds"] == ["calls"] and enqueue["derived"]
    ping = _rel(model, "worker", "api")  # `api-svc` is the api's Kubernetes Service
    assert ping["via"] == "/health"
    assert ping["evidence"][0]["esd"].endswith("main.ping")


def test_outbound_hosts_become_external_systems(repo: Path) -> None:
    model, _ = derive_architecture(repo / ".cdec")
    slack = _rel(model, "api", "hooks.slack.com")
    assert slack["style"] == "sync"
    systems = {s["id"]: s for s in model.to_json()["systems"]}
    assert systems["hooks.slack.com"]["external"] is True


def test_urls_built_at_run_time_stay_unresolved(repo: Path) -> None:
    model, _ = derive_architecture(repo / ".cdec")
    unresolved = model.to_json()["unresolved"]
    assert [(u["container"], u["esd"].rsplit(".", 1)[-1]) for u in unresolved] == [("api", "fetch")]
    assert "run time" in unresolved[0]["reason"]


def test_ambiguous_lanes_are_never_guessed(repo: Path) -> None:
    (repo / "api/app/store.py").write_text(
        "import sqlite3\n\n\ndef load() -> None:\n    sqlite3.connect('x.db')\n", encoding="utf-8")
    (repo / "infra/more.tf").write_text('resource "aws_db_instance" "otherdb" {}\n',
                                        encoding="utf-8")
    model, _ = derive_architecture(repo / ".cdec")
    reasons = [u["reason"] for u in model.to_json()["unresolved"] if u["lane"] == "db"]
    assert reasons and "maindb, otherdb" in reasons[0] and "stores:" in reasons[0]
    (repo / ".cdec/architecture.yaml").write_text("stores:\n  maindb: {lanes: [db]}\n",
                                                  encoding="utf-8")
    model, _ = derive_architecture(repo / ".cdec")
    assert _rel(model, "api", "maindb")["kinds"] == ["R"]


# ---------------------------------------------------------------- declared layer and baseline


def test_declared_relations_and_kinds(repo: Path) -> None:
    (repo / ".cdec/architecture.yaml").write_text(textwrap.dedent("""
        relations:
          - {from: api, to: worker, via: /jobs, kinds: [R]}
          - {from: worker, to: api}
          - {from: web, to: api}
    """), encoding="utf-8")
    model, declared = derive_architecture(repo / ".cdec")
    found = {(f.category, f.detail) for f in compare(model, declared)}
    assert ("undeclared-kind", "undeclared-kind:api->worker:/jobs:calls") in found
    assert ("undeclared", "undeclared:api->hooks.slack.com:/services/T000") in found
    assert ("stale", "stale:web->api") in found
    assert not any(d.startswith(("undeclared:worker", "stale:worker")) for _c, d in found)


def test_the_baseline_turns_changes_into_findings(repo: Path) -> None:
    model, declared = derive_architecture(repo / ".cdec")
    path = repo / ".cdec/architecture.json"
    write_baseline(model, path)
    pinned = json.loads(path.read_text(encoding="utf-8"))
    assert all(isinstance(e, str) for r in pinned["relations"] for e in r["evidence"])
    assert compare(model, declared, load_baseline(path)) == []

    main = repo / "api/app/main.py"
    main.write_text(main.read_text(encoding="utf-8").replace(
        'httpx.post("http://worker/jobs"', 'httpx.post("http://web/jobs"'), encoding="utf-8")
    model, declared = derive_architecture(repo / ".cdec")
    found = {(f.category, f.element, f.detail) for f in compare(model, declared, load_baseline(path))}
    assert found == {("new-relation", "api", "new-relation:api->web:/jobs"),
                     ("removed-relation", "api", "removed-relation:api->worker:/jobs")}


def test_rendering_is_deterministic(repo: Path) -> None:
    a = render_svg(derive_architecture(repo / ".cdec")[0].to_json())
    b = render_svg(derive_architecture(repo / ".cdec")[0].to_json())
    assert a == b and a.startswith("<svg")
    text = render_text(derive_architecture(repo / ".cdec")[0].to_json())
    assert "api → worker (/jobs)" in text and "unresolved" in text


# ---------------------------------------------------------------- CLI and the rule


def test_cli_derive_pin_and_check(repo: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(repo)
    runner = CliRunner()
    r = runner.invoke(app, ["architecture", "--derive"])
    assert r.exit_code == 0, r.output
    declared = (repo / ".cdec/architecture.yaml").read_text(encoding="utf-8")
    assert "from: api" in declared and "to: worker" in declared
    assert runner.invoke(app, ["architecture", "--derive"]).exit_code == 1  # no overwrite

    (repo / ".cdec/rules.yaml").write_text(
        "language: python\nsource: api\nrules:\n  - id: arch\n    type: architecture\n",
        encoding="utf-8")
    r = runner.invoke(app, ["check", "--automatic-exceptions", "reference"])
    assert r.exit_code == 0, r.output
    assert (repo / ".cdec/architecture.json").is_file()

    r = runner.invoke(app, ["architecture", "--format", "json"])
    doc = json.loads(r.stdout)
    assert doc["findings"] == []
    assert all(rel["declared"] and rel["derived"] for rel in doc["relations"])

    (repo / "api/app/extra.py").write_text(
        'import requests\n\n\ndef ping() -> None:\n    requests.get("https://status.example.com/")\n',
        encoding="utf-8")
    r = runner.invoke(app, ["check", "--format", "json"])
    issues = json.loads(r.stdout)["violations"]
    details = sorted(i["signature"] for i in issues if i["rule_id"] == "arch")
    assert details == ["new-container:status.example.com",
                       "new-relation:api->status.example.com:/",
                       "undeclared:api->status.example.com:/"]
    assert all(i["key"].startswith("R-") for i in issues if i["rule_id"] == "arch")
