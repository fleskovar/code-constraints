"""Loops in the tagged sequence diagrams: `loop` fragments, in both languages."""

from __future__ import annotations

from pathlib import Path

import pytest

from code_constraints.core.model import Project, Sequence
from code_constraints.core.xmi_reader import read_project
from code_constraints.core.xmi_writer import write_project
from code_constraints.lint.pipeline import parse_source

FIXTURES = Path(__file__).parent / "fixtures" / "loops"


@pytest.fixture(scope="module", params=["python", "csharp"])
def project(request: pytest.FixtureRequest) -> Project:
    return parse_source(FIXTURES / request.param, request.param)


def _sequence(project: Project, name: str) -> Sequence:
    return next(s for s in project.sequences if s.name == name)


def _frames(project: Project, name: str) -> list[tuple[str, str, list[str]]]:
    """(kind, label, calls inside) of each fragment, outermost first."""
    seq = _sequence(project, name)
    rows = sorted(seq.fragments, key=lambda f: (f.start_row, -f.end_row))
    return [
        (f.kind, f.label, [
            m.label.lower() for m in seq.messages[f.start_row : f.end_row + 1] if not m.is_return
        ])
        for f in rows
    ]


def _calls(project: Project, name: str) -> list[str]:
    return [m.label.lower() for m in _sequence(project, name).messages if not m.is_return]


PASS = [["hasnext()", "has_next()"], ["pop()"], ["run()"], ["steps()"], ["apply()"]]


def test_a_while_is_a_loop_frame_with_its_condition_and_its_nested_frames(project: Project) -> None:
    frames = _frames(project, "drain")
    loop, opt, inner = frames[:3]
    assert loop[0] == "loop" and loop[1].startswith("while")
    assert len(loop[2]) == len(PASS) and all(c in names for c, names in zip(loop[2], PASS, strict=True))
    assert opt[0] == "opt" and opt[2] == ["run()"]
    # The collection is read once, before the passes.
    assert inner[0] == "loop" and inner[2] == ["apply()"]


def test_calls_after_a_loop_are_outside_its_frame(project: Project) -> None:
    seq = _sequence(project, "drain")
    last = max(f.end_row for f in seq.fragments)
    after = [m.label.lower() for m in seq.messages[last + 1 :] if not m.is_return]
    assert after == (["empty()", "total()"] if project.source_language == "python" else ["total()"])


def test_loops_inside_plain_blocks_keep_their_frame(project: Project) -> None:
    labels = [f[1] for f in _frames(project, "blocks")]
    assert labels == (
        ["for item in stream.read()", "while True", "while store.busy()"]
        if project.source_language == "python"
        else ["while (held.Busy())", "foreach (var x in store.All())", "while (true)", "while (store.Busy())"]
    )


def test_a_plain_block_keeps_every_call_in_order(project: Project) -> None:
    calls = _calls(project, "blocks")
    tail = calls[calls.index("reset()") :]
    expected = ["reset()", "commit()", "close()", "state()", "busy()", "wait()", "reopen()"]
    if project.source_language == "csharp":
        expected.remove("commit()")
    assert tail == expected


def test_a_region_inside_a_loop_body_gives_a_diagram(project: Project) -> None:
    assert _calls(project, "one_pass") == ["receive()", "ok()", "ack()"]


def test_the_fragments_survive_the_xmi(project: Project, tmp_path: Path) -> None:
    write_project(project, tmp_path / "m.xmi")
    for name in ("drain", "blocks"):
        again = _sequence(read_project(tmp_path / "m.xmi"), name)
        assert again.fragments == _sequence(project, name).fragments


def test_do_and_for_in_csharp() -> None:
    frames = _frames(parse_source(FIXTURES / "csharp", "csharp"), "drain")
    assert ("loop", "do while (log.Dirty())", ["flush()", "dirty()"]) in frames
    header = "for (int i = queue.First(); i < queue.Last(); i = queue.After(i))"
    # The initializer runs once, the condition and the update on each pass.
    assert ("loop", header, ["last()", "touch()", "after()"]) in frames


def test_a_region_in_a_deep_block_in_python() -> None:
    project = parse_source(FIXTURES / "python", "python")
    assert _calls(project, "deep") == ["close()"]
    activity = next(a for a in project.activities if a.name == "second_arm")
    assert [n.label for n in activity.nodes if n.kind == "decision"] == ["while bus.waiting()"]


def test_a_loop_with_no_call_has_no_frame() -> None:
    seq = _sequence(parse_source(FIXTURES / "python", "python"), "no_calls")
    assert seq.fragments == [] and len(seq.messages) == 2


def test_csharp_activity_shows_foreach_and_do() -> None:
    project = parse_source(FIXTURES / "csharp", "csharp")
    walk = next(a for a in project.activities if a.name == "walk")
    assert len([n for n in walk.nodes if n.kind == "decision"]) == 2
