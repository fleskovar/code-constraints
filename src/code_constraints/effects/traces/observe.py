"""What a span says the code did (spec 14.2): an observed effect.

Resource spans follow the OpenTelemetry semantic conventions:

* database spans (`db.system`, `db.operation`, `db.sql.table`, or the
  statement): R for reads (`SELECT`, `GET`, `find`), W otherwise, the table or
  collection as target;
* messaging spans (`messaging.system`, `messaging.operation`,
  `messaging.destination.name`): E for publish/send, R for receive/process;
* HTTP client spans (`http.request.method`, `url.full`): R for GET, HEAD and
  OPTIONS, W otherwise (as the starter packs classify them), the host and path
  as target.

An observation lands on a lane of the behaviour model by the lane's name, by
`system:` on the lane in `.cdec/effects.yaml` (`resources: {db: {system:
postgresql}}`), or by the lane's category (lane `db` takes SQL and document
stores, `cache` Redis and Memcached, `kafka` Kafka, ...).
"""

from __future__ import annotations

import fnmatch
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any
from urllib.parse import urlsplit

from code_constraints.effects.traces.otlp import Span

if TYPE_CHECKING:
    from code_constraints.effects import BehaviourModel

SYSTEM_CATEGORY: dict[str, str] = {
    **{s: "sql" for s in ("postgresql", "postgres", "mysql", "mariadb", "mssql",
                          "microsoft.sql_server", "sqlite", "oracle", "oracle.db", "db2",
                          "cockroachdb", "h2", "derby", "hsqldb", "trino", "clickhouse",
                          "other_sql")},
    **{s: "document" for s in ("mongodb", "couchdb", "couchbase", "dynamodb",
                               "aws.dynamodb", "cosmosdb", "azure.cosmosdb", "cassandra",
                               "firestore")},
    **{s: "cache" for s in ("redis", "memcached", "valkey")},
    **{s: "search" for s in ("elasticsearch", "opensearch")},
    "kafka": "kafka", "rabbitmq": "amqp", "amqp": "amqp", "nats": "nats",
    "aws_sqs": "sqs", "aws.sqs": "sqs", "aws.sns": "sns", "gcp_pubsub": "pubsub",
    "servicebus": "servicebus", "azure.servicebus": "servicebus",
}

#: lane name -> the categories it serves (shared with the architecture view)
LANE_CATEGORIES: dict[str, tuple[str, ...]] = {
    "db": ("sql", "document"), "sql": ("sql",), "cache": ("cache",), "redis": ("cache",),
    "kafka": ("kafka",), "amqp": ("amqp",), "rabbitmq": ("amqp",), "nats": ("nats",),
    "sqs": ("sqs",), "sns": ("sns",), "pubsub": ("pubsub",), "servicebus": ("servicebus",),
    "search": ("search",), "http": ("http",), "network": ("http",),
}

_READS = {"select", "get", "mget", "hget", "hgetall", "hmget", "smembers", "lrange", "zrange",
          "exists", "ttl", "keys", "scan", "find", "findone", "aggregate", "count",
          "countdocuments", "query", "getitem", "batchgetitem", "search", "show", "describe",
          "with", "explain"}
_HTTP_READS = {"GET", "HEAD", "OPTIONS"}
_PUBLISH = {"publish", "send", "create"}
_TABLE = re.compile(r"\b(?:from|into|update|join|table)\s+[\"`\[]?([A-Za-z_][\w.]*)",
                    re.IGNORECASE)


@dataclass(frozen=True)
class Observation:
    kind: str  # R | W | E
    category: str  # sql, cache, kafka, http, ...
    system: str  # postgresql, redis, kafka, http
    target: str  # table, topic, host/path; "" when unknown
    span: Span

    @property
    def text(self) -> str:
        what = f"{self.system}" + (f" ({self.target})" if self.target else "")
        return f"{self.kind} {what}"


def observe(span: Span) -> Observation | None:
    """The effect a span records, or None for spans that only show control flow."""
    system = str(span.attr("db.system.name", "db.system") or "").lower()
    if system:
        statement = str(span.attr("db.query.text", "db.statement") or "")
        op = str(span.attr("db.operation.name", "db.operation") or "").lower()
        if not op and statement:
            op = statement.split(None, 1)[0].lower()
        if not op:
            op = span.name.split(None, 1)[0].lower() if span.name else ""
        target = str(span.attr("db.collection.name", "db.sql.table", "db.mongodb.collection",
                               "db.cosmosdb.container") or "")
        if not target and statement:
            m = _TABLE.search(statement)
            target = m.group(1) if m else ""
        kind = "R" if op.replace(" ", "") in _READS else "W"
        return Observation(kind, SYSTEM_CATEGORY.get(system, system), system,
                           target.lower(), span)
    msys = str(span.attr("messaging.system") or "").lower()
    if msys:
        op = str(span.attr("messaging.operation.type", "messaging.operation") or "").lower()
        if not op:
            op = "publish" if span.kind == "producer" else "receive"
        dest = str(span.attr("messaging.destination.name", "messaging.destination") or "")
        kind = "E" if op in _PUBLISH else "R"
        return Observation(kind, SYSTEM_CATEGORY.get(msys, msys), msys, dest, span)
    method = str(span.attr("http.request.method", "http.method") or "").upper()
    if method and span.kind == "client":
        url = str(span.attr("url.full", "http.url") or "")
        parts = urlsplit(url) if url else None
        host = (parts.hostname if parts else None) or \
            str(span.attr("server.address", "net.peer.name", "http.host") or "")
        path = (parts.path if parts else "") or str(span.attr("url.path") or "")
        kind = "R" if method in _HTTP_READS else "W"
        return Observation(kind, "http", "http", f"{host}{path}", span)
    return None


# ------------------------------------------------------------------ lanes


def _lane_system(model: BehaviourModel | None, lane: str) -> str:
    if model is None:
        return ""
    spec = model.library.resources.get(lane) or {}
    return str(spec.get("system") or "").lower()


def lane_matches(model: BehaviourModel | None, lane: str, obs: Observation) -> bool:
    if not lane or lane in ("?", "self", "ambient"):
        return False
    declared = _lane_system(model, lane)
    if declared:
        return declared == obs.system or SYSTEM_CATEGORY.get(declared) == obs.category
    low = lane.lower()
    return low in (obs.system, obs.category) or obs.category in LANE_CATEGORIES.get(low, ())


def kind_matches(static: str, observed: str) -> bool:
    if static == observed:
        return True
    return observed == "W" and static in ("M", "E") or observed == "E" and static == "W"


def target_matches(static: str, observed: str) -> bool:
    if not static or not observed:
        return True
    s, o = static.lower(), observed.lower()
    if any(c in s for c in "*?[{"):
        return fnmatch.fnmatchcase(o, re.sub(r"\{[^}]*\}", "*", s))
    return s == o or o.endswith("." + s) or s.endswith("." + o)


def compatible(model: BehaviourModel | None, effect: dict[str, Any], obs: Observation) -> bool:
    return kind_matches(str(effect.get("kind")), obs.kind) and \
        lane_matches(model, str(effect.get("lane", "")), obs) and \
        target_matches(str(effect.get("target", "")), obs.target)


def lane_for(model: BehaviourModel | None, obs: Observation, present: list[str]) -> str:
    """The lane an observation fills a `?` with: one the diagram already has,
    else one the library rules use, else the category's conventional lane."""
    for lane in present:
        if lane_matches(model, lane, obs):
            return lane
    if model is not None:
        names = sorted({r.lane for r in model.library.rules if r.lane} |
                       set(model.library.resources))
        for lane in names:
            if lane_matches(model, lane, obs):
                return lane
    for lane, cats in LANE_CATEGORIES.items():
        if obs.category in cats:
            return lane
    return obs.system


__all__ = ["LANE_CATEGORIES", "SYSTEM_CATEGORY", "Observation", "compatible", "kind_matches",
           "lane_for", "lane_matches", "observe", "target_matches"]
