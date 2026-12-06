"""Containers, stores, topics and multiplicity from a repository (spec 21.2).

Sources, each optional:

- **Entry points.** A `.csproj` on the web or worker SDK (ASP.NET Core, a
  generic host), a Python module that builds a FastAPI, Flask, Starlette,
  Quart or Sanic app (or a Django `manage.py`), a `package.json` with a `main`,
  a `bin` or a `start` script. The folder of the entry point's project file is
  the container's code.
- **Compose files.** A service with `build:` is the container whose code is in
  its build context. A service with only `image:` is a store, a broker or an
  opaque service, by image name. `deploy.replicas` or `scale` set
  multiplicity, and `environment` and `depends_on` record which hosts the
  service talks to.
- **Kubernetes manifests.** Deployments, StatefulSets, DaemonSets, Jobs and
  CronJobs, matched to containers by name; `replicas` and a
  HorizontalPodAutoscaler's `maxReplicas` set multiplicity; Services add host
  names.
- **Helm charts.** `Chart.yaml` names the container, `values.yaml` gives
  `replicaCount` and `autoscaling`.
- **Terraform.** Managed databases, caches, brokers, queues and topics.
"""

from __future__ import annotations

import json
import os
import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

SKIP_DIRS = frozenset({
    "node_modules", ".git", ".venv", "venv", "env", "__pycache__", "bin", "obj", "dist",
    "build", ".cdec", ".tox", ".mypy_cache", ".pytest_cache", ".ruff_cache", "Library",
    "Temp", ".next", ".svelte-kit", "coverage", ".idea", ".vs", ".vscode", "target",
})
COMPOSE_NAMES = ("docker-compose.yml", "docker-compose.yaml", "compose.yml", "compose.yaml")

#: image name fragment -> (kind, category, technology)
_IMAGES: tuple[tuple[str, str, str, str], ...] = (
    ("postgis", "store", "sql", "PostGIS"),
    ("postgres", "store", "sql", "PostgreSQL"),
    ("mysql", "store", "sql", "MySQL"),
    ("mariadb", "store", "sql", "MariaDB"),
    ("mssql", "store", "sql", "SQL Server"),
    ("sqlserver", "store", "sql", "SQL Server"),
    ("cockroach", "store", "sql", "CockroachDB"),
    ("mongo", "store", "document", "MongoDB"),
    ("redis", "store", "cache", "Redis"),
    ("valkey", "store", "cache", "Valkey"),
    ("memcached", "store", "cache", "Memcached"),
    ("elasticsearch", "store", "search", "Elasticsearch"),
    ("opensearch", "store", "search", "OpenSearch"),
    ("minio", "store", "blob", "MinIO"),
    ("redpanda", "topic", "kafka", "Redpanda"),
    ("kafka", "topic", "kafka", "Kafka"),
    ("rabbitmq", "topic", "amqp", "RabbitMQ"),
    ("nats", "topic", "nats", "NATS"),
)
#: infrastructure the view leaves out
_INFRA_IMAGES = ("zookeeper", "kafka-ui", "pgadmin", "adminer", "jaeger", "otel", "prometheus",
                 "grafana", "traefik", "nginx", "envoy", "mailhog", "localstack")

#: Terraform resource type -> (kind, category, technology)
_TERRAFORM: dict[str, tuple[str, str, str]] = {
    "aws_db_instance": ("store", "sql", "Amazon RDS"),
    "aws_rds_cluster": ("store", "sql", "Amazon Aurora"),
    "google_sql_database_instance": ("store", "sql", "Cloud SQL"),
    "azurerm_postgresql_server": ("store", "sql", "Azure Database for PostgreSQL"),
    "azurerm_postgresql_flexible_server": ("store", "sql", "Azure Database for PostgreSQL"),
    "azurerm_mssql_server": ("store", "sql", "Azure SQL"),
    "azurerm_mysql_flexible_server": ("store", "sql", "Azure Database for MySQL"),
    "aws_dynamodb_table": ("store", "document", "DynamoDB"),
    "aws_elasticache_cluster": ("store", "cache", "ElastiCache"),
    "aws_elasticache_replication_group": ("store", "cache", "ElastiCache"),
    "google_redis_instance": ("store", "cache", "Memorystore"),
    "azurerm_redis_cache": ("store", "cache", "Azure Cache for Redis"),
    "aws_s3_bucket": ("store", "blob", "Amazon S3"),
    "aws_msk_cluster": ("topic", "kafka", "Amazon MSK"),
    "aws_sqs_queue": ("topic", "sqs", "Amazon SQS"),
    "aws_sns_topic": ("topic", "sns", "Amazon SNS"),
    "google_pubsub_topic": ("topic", "pubsub", "Pub/Sub"),
    "azurerm_servicebus_queue": ("topic", "servicebus", "Azure Service Bus"),
    "azurerm_servicebus_topic": ("topic", "servicebus", "Azure Service Bus"),
}
_TF_RESOURCE = re.compile(r'^\s*resource\s+"(\w+)"\s+"([\w-]+)"', re.MULTILINE)
_PY_APP = re.compile(r"\b(FastAPI|Flask|Starlette|Quart|Sanic)\s*\(")
_PY_PROJECT = ("pyproject.toml", "setup.py", "setup.cfg", "requirements.txt", "Dockerfile")
_HOST = re.compile(r"(?:://(?:[^@/\s]*@)?|(?:Host|Server|host|server)=)([A-Za-z][\w.-]*)")
_HOST_PORT = re.compile(r"^([A-Za-z][\w.-]*):\d+\b")
_NODE_SERVERS = (("@nestjs/core", "NestJS"), ("fastify", "Fastify"), ("express", "Express"),
                 ("koa", "Koa"), ("@hapi/hapi", "hapi"), ("hono", "Hono"))
_NODE_APPS = (("@sveltejs/kit", "SvelteKit"), ("svelte", "Svelte"), ("next", "Next.js"),
              ("react", "React"), ("vue", "Vue"), ("@angular/core", "Angular"), ("vite", "Vite"))


@dataclass
class Container:
    id: str
    label: str
    kind: str  # service | app | job | store | topic | external
    technology: str = ""
    multiplicity: str = "?"
    system: str = ""
    #: the container's code, relative to the root ("" for none)
    path: str = ""
    language: str = ""
    #: store/broker category (`sql`, `cache`, `kafka`, ...)
    category: str = ""
    sources: list[dict[str, Any]] = field(default_factory=list)
    #: host names other containers reach it by
    hosts: set[str] = field(default_factory=set)
    #: host names this container's configuration mentions
    refs: set[str] = field(default_factory=set)
    #: lanes that land on this container (declared, or a built-in SDK lane)
    lanes: list[str] = field(default_factory=list)
    owner: str = ""

    def source(self, file: str, line: int = 0) -> None:
        loc = {"file": file, "line": line}
        if loc not in self.sources:
            self.sources.append(loc)

    def replicas(self, n: int | None) -> None:
        if n is None:
            return
        value = "N" if n > 1 else "1"
        if self.multiplicity != "N":
            self.multiplicity = value

    def to_json(self) -> dict[str, Any]:
        out: dict[str, Any] = {"id": self.id, "label": self.label, "system": self.system,
                               "kind": self.kind}
        if self.technology:
            out["technology"] = self.technology
        if self.kind != "external":
            out["multiplicity"] = self.multiplicity
        if self.path:
            out["path"] = self.path
        if self.language:
            out["language"] = self.language
        out["sources"] = sorted(self.sources, key=lambda s: (s["file"], s["line"]))
        if self.owner:
            out["owner"] = self.owner
        return out


@dataclass
class _Unit:
    """A code entry point: its project folder, language and technology."""

    path: str
    language: str
    technology: str
    kind: str
    source: str


def walk(root: Path) -> Iterator[tuple[Path, list[str]]]:
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = sorted(d for d in dirnames if d not in SKIP_DIRS and not d.startswith("."))
        yield Path(dirpath), sorted(filenames)


def rel(root: Path, path: Path) -> str:
    out = path.relative_to(root).as_posix()
    return "" if out == "." else out


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9_.-]+", "-", text.lower()).strip("-") or "app"


def discover(root: Path) -> dict[str, Container]:
    """Every container under `root`, by id."""
    root = root.resolve()
    units = _code_units(root)
    out: dict[str, Container] = {}
    by_path: dict[str, Container] = {}

    def code_container(cid: str, unit: _Unit) -> Container:
        c = out.get(cid)
        if c is None:
            c = out[cid] = Container(cid, cid, unit.kind)
        c.kind, c.technology, c.path, c.language = unit.kind, unit.technology, unit.path, \
            unit.language
        c.source(unit.source)
        c.hosts.add(cid)
        by_path[unit.path] = c
        return c

    compose = _compose_files(root)
    for cfile in compose:
        _from_compose(root, cfile, units, out, code_container)
    for unit in units:
        if unit.path in by_path:
            continue
        cid = slug(Path(unit.path).name if unit.path else root.name)
        while cid in out and out[cid].path != unit.path:
            cid += "-2"
        code_container(cid, unit)
    _from_kubernetes(root, out)
    _from_helm(root, out)
    _from_terraform(root, out)
    return out


# ------------------------------------------------------------------ code units


def _code_units(root: Path) -> list[_Unit]:
    units: dict[str, _Unit] = {}
    for d, files in walk(root):
        for f in files:
            path = d / f
            if f.endswith(".csproj"):
                unit = _csproj(root, path)
            elif f == "package.json":
                unit = _package_json(root, path)
            elif f.endswith(".py"):
                unit = _python(root, path)
            else:
                continue
            if unit is not None and unit.path not in units:
                units[unit.path] = unit
    return [units[k] for k in sorted(units)]


def _csproj(root: Path, path: Path) -> _Unit | None:
    text = _read(path)
    sdk = re.search(r'<Project\s+Sdk="([^"]+)"', text)
    sdk_name = sdk.group(1) if sdk else ""
    exe = re.search(r"<OutputType>\s*(Exe|WinExe)\s*</OutputType>", text)
    if sdk_name.endswith(".Web") or "Microsoft.NET.Sdk.Web" in text:
        kind, tech = "service", "ASP.NET Core"
    elif sdk_name.endswith(".Worker"):
        kind, tech = "service", ".NET Worker"
    elif exe:
        kind, tech = "app", ".NET"
    else:
        return None  # a library
    return _Unit(rel(root, path.parent), "csharp", tech, kind, rel(root, path))


def _package_json(root: Path, path: Path) -> _Unit | None:
    try:
        data = json.loads(_read(path) or "{}")
    except ValueError:
        return None
    if not isinstance(data, dict):
        return None
    deps = {**(data.get("dependencies") or {}), **(data.get("devDependencies") or {})}
    scripts = data.get("scripts") or {}
    tech = next((t for name, t in _NODE_SERVERS if name in deps), "")
    app = next((t for name, t in _NODE_APPS if name in deps), "")
    if not (tech or app or data.get("main") or data.get("bin") or "start" in scripts):
        return None
    folder = path.parent
    has_ts = any(f.endswith((".ts", ".tsx", ".mts", ".cts")) and not f.endswith(".d.ts")
                 for _d, files in walk(folder) for f in files)
    kind = "service" if tech or not app else "app"
    technology = f"Node ({tech})" if tech else (app or "Node")
    return _Unit(rel(root, folder), "typescript" if has_ts else "javascript", technology, kind,
                 rel(root, path))


def _python(root: Path, path: Path) -> _Unit | None:
    text = _read(path)
    m = _PY_APP.search(text)
    if m is not None:
        tech, kind = m.group(1), "service"
    elif path.name == "manage.py" and "django" in text.lower():
        tech, kind = "Django", "service"
    else:
        return None
    folder = path.parent
    cur = folder
    while True:
        if any((cur / marker).exists() for marker in _PY_PROJECT):
            folder = cur
            break
        if cur == root or cur.parent == cur:
            # no project file: the top folder below the root that holds the app
            parts = path.relative_to(root).parts
            folder = root / parts[0] if len(parts) > 1 else root
            break
        cur = cur.parent
    line = text[: m.start()].count("\n") + 1 if m is not None else 1
    return _Unit(rel(root, folder), "python", tech, kind, f"{rel(root, path)}:{line}")


# ------------------------------------------------------------------ compose


def _compose_files(root: Path) -> list[Path]:
    found: list[Path] = []
    for d, files in walk(root):
        if len(d.relative_to(root).parts) > 2:
            continue
        found.extend(d / f for f in files if f in COMPOSE_NAMES)
    return found


def _from_compose(root: Path, cfile: Path, units: list[_Unit], out: dict[str, Container],
                  code_container: Any) -> None:
    data = _yaml(cfile)
    services = data.get("services") if isinstance(data, dict) else None
    if not isinstance(services, dict):
        return
    where = rel(root, cfile)
    unit_by_path = {u.path: u for u in units}
    for name, svc in services.items():
        if not isinstance(svc, dict):
            continue
        cid = slug(str(name))
        build = svc.get("build")
        context = build.get("context") if isinstance(build, dict) else build
        image = str(svc.get("image") or "")
        if context:
            folder = (cfile.parent / str(context)).resolve()
            path = rel(root, folder) if folder.is_relative_to(root) else ""
            unit = unit_by_path.get(path) or _Unit(path, _guess_language(folder), "", "service",
                                                     where)
            c = code_container(cid, unit)
        else:
            classified = classify_image(image)
            if classified is None:
                continue
            kind, category, tech = classified
            c = out.setdefault(cid, Container(cid, cid, kind))
            c.kind, c.category, c.technology = kind, category, tech
            c.hosts.add(cid)
        c.source(where)
        c.hosts.add(str(name))
        deploy: dict[str, Any] = svc["deploy"] if isinstance(svc.get("deploy"), dict) else {}
        # compose starts one instance unless told otherwise
        c.replicas(_int(deploy.get("replicas", svc.get("scale", 1))))
        c.refs.update(_env_hosts(svc.get("environment")))
        deps = svc.get("depends_on")
        if isinstance(deps, dict):
            deps = list(deps)
        if isinstance(deps, list):
            c.refs.update(str(x) for x in deps)


def classify_image(image: str) -> tuple[str, str, str] | None:
    """`postgres:16` -> ("store", "sql", "PostgreSQL 16"); None for infrastructure."""
    if not image:
        return ("service", "", "")
    name, _, tag = image.rpartition(":") if ":" in image.rsplit("/", 1)[-1] else (image, "", "")
    base = name.rsplit("/", 1)[-1].lower()
    if any(infra in base for infra in _INFRA_IMAGES):
        return None
    m = re.match(r"^\d+(\.\d+)*", tag or "")
    version = m.group(0) if m else ""
    for fragment, kind, category, tech in _IMAGES:
        if fragment in base:
            return kind, category, f"{tech} {version}".strip()
    return "service", "", image


def _env_hosts(env: Any) -> set[str]:
    values: list[str] = []
    if isinstance(env, dict):
        values = [str(v) for v in env.values() if v is not None]
    elif isinstance(env, list):
        values = [str(x).partition("=")[2] for x in env]
    hosts: set[str] = set()
    for v in values:
        hosts.update(m.group(1) for m in _HOST.finditer(v))
        for part in re.split(r"[,;\s]+", v):
            m = _HOST_PORT.match(part)
            if m:
                hosts.add(m.group(1))
    return hosts


def _guess_language(folder: Path) -> str:
    if not folder.is_dir():
        return ""
    if any(folder.glob("*.csproj")):
        return "csharp"
    if (folder / "package.json").is_file():
        return "typescript"
    if any((folder / m).exists() for m in _PY_PROJECT):
        return "python"
    return ""


# ------------------------------------------------------------------ kubernetes, helm, terraform


_WORKLOADS = ("Deployment", "StatefulSet", "DaemonSet", "Job", "CronJob")


def _from_kubernetes(root: Path, out: dict[str, Container]) -> None:
    hpas: list[tuple[str, int | None, str]] = []
    for d, files in walk(root):
        for f in files:
            if not f.endswith((".yaml", ".yml")) or f in COMPOSE_NAMES or \
                    f in ("Chart.yaml", "values.yaml") or (d / "Chart.yaml").exists():
                continue
            path = d / f
            for doc in _yaml_all(path):
                if not isinstance(doc, dict) or not isinstance(doc.get("metadata"), dict):
                    continue
                kind, name = doc.get("kind"), str(doc["metadata"].get("name") or "")
                if not name:
                    continue
                where = rel(root, path)
                if kind in _WORKLOADS:
                    _workload(doc, str(kind), name, where, out)
                elif kind == "HorizontalPodAutoscaler":
                    spec = doc.get("spec") or {}
                    target = str((spec.get("scaleTargetRef") or {}).get("name") or "")
                    hpas.append((target, _int(spec.get("maxReplicas")), where))
                elif kind == "Service":
                    selector = ((doc.get("spec") or {}).get("selector") or {})
                    app = str(selector.get("app") or selector.get("app.kubernetes.io/name") or
                              name)
                    c = out.get(slug(app)) or out.get(slug(name))
                    if c is not None:
                        c.hosts.add(name)
    for target, max_replicas, where in hpas:
        c = out.get(slug(target))
        if c is not None:
            c.replicas(max_replicas)
            c.source(where)


def _workload(doc: dict[str, Any], kind: str, name: str, where: str,
              out: dict[str, Container]) -> None:
    spec = doc.get("spec") or {}
    pod = spec
    if kind == "CronJob":
        pod = ((spec.get("jobTemplate") or {}).get("spec") or {})
    template = ((pod.get("template") or {}).get("spec") or {})
    images = [str(c.get("image") or "") for c in template.get("containers") or []
              if isinstance(c, dict)]
    image = images[0] if images else ""
    cid = slug(name)
    c = out.get(cid)
    if c is None and image:
        short = slug(image.rsplit("/", 1)[-1].split(":", 1)[0])
        c = out.get(short)
    if c is None:
        classified = classify_image(image)
        if classified is None:
            return
        ckind, category, tech = classified
        c = out[cid] = Container(cid, cid, ckind, technology=tech, category=category)
        c.hosts.add(cid)
    if kind in ("Job", "CronJob") and c.kind in ("service", "app"):
        c.kind = "job"
    c.source(where)
    c.hosts.add(name)
    c.replicas(_int(spec.get("replicas")) if kind in ("Deployment", "StatefulSet") else None)
    for container in template.get("containers") or []:
        if isinstance(container, dict):
            env = {str(e.get("name")): e.get("value") for e in container.get("env") or []
                   if isinstance(e, dict) and e.get("value") is not None}
            c.refs.update(_env_hosts(env))


def _from_helm(root: Path, out: dict[str, Container]) -> None:
    for d, files in walk(root):
        if "Chart.yaml" not in files:
            continue
        chart = _yaml(d / "Chart.yaml")
        name = str(chart.get("name") or "") if isinstance(chart, dict) else ""
        c = out.get(slug(name)) if name else None
        if c is None:
            continue
        c.source(rel(root, d / "Chart.yaml"))
        values = _yaml(d / "values.yaml") if (d / "values.yaml").is_file() else {}
        if isinstance(values, dict):
            c.replicas(_int(values.get("replicaCount")))
            auto = values.get("autoscaling")
            if isinstance(auto, dict) and auto.get("enabled"):
                c.replicas(_int(auto.get("maxReplicas")))


def _from_terraform(root: Path, out: dict[str, Container]) -> None:
    for d, files in walk(root):
        for f in files:
            if not f.endswith(".tf"):
                continue
            text = _read(d / f)
            for m in _TF_RESOURCE.finditer(text):
                known = _TERRAFORM.get(m.group(1))
                if known is None:
                    continue
                kind, category, tech = known
                cid = slug(m.group(2))
                c = out.setdefault(cid, Container(cid, cid, kind, technology=tech,
                                                  category=category))
                c.hosts.add(cid)
                c.source(rel(root, d / f), text[: m.start()].count("\n") + 1)


# ------------------------------------------------------------------ helpers


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _yaml(path: Path) -> Any:
    try:
        return yaml.safe_load(_read(path)) or {}
    except yaml.YAMLError:
        return {}


def _yaml_all(path: Path) -> list[Any]:
    text = _read(path)
    if "{{" in text:  # a template, not a manifest
        return []
    try:
        return list(yaml.safe_load_all(text))
    except yaml.YAMLError:
        return []


def _int(value: Any) -> int | None:
    try:
        return int(value) if value is not None else None
    except (TypeError, ValueError):
        return None


__all__ = ["Container", "classify_image", "discover", "slug", "walk"]
