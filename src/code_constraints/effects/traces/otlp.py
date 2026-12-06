"""OpenTelemetry spans from OTLP/JSON files (spec 14.1).

Accepted inputs, all in the OTLP/JSON encoding the collector's file exporter
writes:

* one export object, `{"resourceSpans": [...]}`;
* a list of export objects;
* JSON lines, one export object per line.

Attribute values may be OTLP `AnyValue`s (`{"stringValue": ...}`) or plain
JSON values, so hand-written traces stay short.
"""

from __future__ import annotations

import json
from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

_KINDS = {0: "internal", 1: "internal", 2: "server", 3: "client", 4: "producer",
          5: "consumer"}


class TraceFileError(ValueError):
    pass


@dataclass
class Span:
    trace: str
    id: str
    parent: str
    name: str
    kind: str  # internal | server | client | producer | consumer
    start: int  # unix ns
    end: int
    service: str
    attrs: dict[str, Any] = field(default_factory=dict)
    error: bool = False
    source: str = ""  # the file it came from

    @property
    def key(self) -> tuple[str, str]:
        return (self.trace, self.id)

    def attr(self, *names: str) -> Any:
        for n in names:
            v = self.attrs.get(n)
            if v not in (None, ""):
                return v
        return None

    @property
    def file(self) -> str:
        return str(self.attr("code.file.path", "code.filepath") or "").replace("\\", "/")

    @property
    def line(self) -> int:
        try:
            return int(self.attr("code.line.number", "code.lineno") or 0)
        except (TypeError, ValueError):
            return 0

    @property
    def function(self) -> str:
        """`code.namespace` + `code.function`, or `code.function.name` (which
        newer conventions qualify)."""
        fn = str(self.attr("code.function.name", "code.function") or "")
        ns = str(self.attr("code.namespace") or "")
        if fn and ns and not fn.startswith(ns + "."):
            return f"{ns}.{fn}"
        return fn

    @property
    def is_function(self) -> bool:
        return bool(self.attr("code.function.name", "code.function"))


def _value(v: Any) -> Any:
    if not isinstance(v, dict):
        return v
    for k in ("stringValue", "boolValue", "doubleValue"):
        if k in v:
            return v[k]
    if "intValue" in v:
        try:
            return int(v["intValue"])
        except (TypeError, ValueError):
            return v["intValue"]
    if "arrayValue" in v:
        return [_value(x) for x in (v["arrayValue"] or {}).get("values") or []]
    if "kvlistValue" in v:
        return _attrs((v["kvlistValue"] or {}).get("values") or [])
    return v


def _attrs(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return {str(k): _value(v) for k, v in raw.items()}
    out: dict[str, Any] = {}
    for item in raw or []:
        if isinstance(item, dict) and "key" in item:
            out[str(item["key"])] = _value(item.get("value"))
    return out


def _kind(raw: Any) -> str:
    if isinstance(raw, int):
        return _KINDS.get(raw, "internal")
    text = str(raw or "").lower().removeprefix("span_kind_")
    return text if text in _KINDS.values() else "internal"


def _error(raw: Any) -> bool:
    code = (raw or {}).get("code") if isinstance(raw, dict) else raw
    return code in (2, "2", "STATUS_CODE_ERROR", "ERROR", "error")


def _ns(raw: Any) -> int:
    try:
        return int(raw or 0)
    except (TypeError, ValueError):
        return 0


def _spans_of(export: Any, source: str) -> Iterator[Span]:
    if not isinstance(export, dict) or "resourceSpans" not in export:
        raise TraceFileError(f"{source}: not an OTLP/JSON trace export (no 'resourceSpans')")
    for rs in export.get("resourceSpans") or []:
        resource = _attrs((rs.get("resource") or {}).get("attributes"))
        service = str(resource.get("service.name") or "")
        scopes = rs.get("scopeSpans") or rs.get("instrumentationLibrarySpans") or []
        for ss in scopes:
            for sp in ss.get("spans") or []:
                attrs = _attrs(sp.get("attributes"))
                yield Span(
                    trace=str(sp.get("traceId") or ""),
                    id=str(sp.get("spanId") or ""),
                    parent=str(sp.get("parentSpanId") or ""),
                    name=str(sp.get("name") or ""),
                    kind=_kind(sp.get("kind")),
                    start=_ns(sp.get("startTimeUnixNano")),
                    end=_ns(sp.get("endTimeUnixNano")),
                    service=str(attrs.get("service.name") or service),
                    attrs=attrs,
                    error=_error(sp.get("status")),
                    source=source,
                )


def load_spans(paths: Iterable[Path]) -> list[Span]:
    """Every span of the given files, in file order."""
    out: list[Span] = []
    for path in paths:
        text = Path(path).read_text(encoding="utf-8")
        source = Path(path).name
        try:
            docs: list[Any] = [json.loads(text)]
        except json.JSONDecodeError:
            try:
                docs = [json.loads(line) for line in text.splitlines() if line.strip()]
            except json.JSONDecodeError as exc:
                raise TraceFileError(f"{source}: not JSON or JSON lines: {exc}") from exc
        for doc in docs:
            for export in doc if isinstance(doc, list) else [doc]:
                out.extend(_spans_of(export, source))
    return out


def expand(patterns: Iterable[str], base: Path) -> list[Path]:
    """Files named by paths or globs, relative to `base`; a folder means every
    `*.json` and `*.jsonl` file under it."""
    found: list[Path] = []
    for pat in patterns:
        p = Path(pat)
        p = p if p.is_absolute() else base / p
        if p.is_dir():
            hits = sorted([*p.rglob("*.json"), *p.rglob("*.jsonl")])
        elif any(c in pat for c in "*?["):
            anchor = Path(p.anchor) if p.is_absolute() else base
            rel = str(p.relative_to(anchor)) if p.is_absolute() else pat
            hits = sorted(x for x in anchor.glob(rel) if x.is_file())
        else:
            hits = [p] if p.is_file() else []
        for h in hits:
            if h not in found:
                found.append(h)
    return found


__all__ = ["Span", "TraceFileError", "expand", "load_spans"]
