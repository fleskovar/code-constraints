"""A layered layout, left to right: who depends on whom gives the columns.

`layered()` is a pure function from boxes and links to coordinates, so the same
graph always gives the same drawing. The steps are the usual ones (Sugiyama):

1. **Order.** The boxes that mostly use others come first, the boxes that are
   mostly used come last. A link against this order closes a cycle.
2. **Columns.** A box is right of every box that uses it. A column that is too
   high spills into the next one.
3. **Rows.** Sweeps over the columns put each box near its neighbours, and keep
   the order with the fewest crossings.
4. **Heights.** Each box moves towards the ports that it connects to.
5. **Routes.** Every link leaves on the right side of its source and enters on
   the left side of its target. A link that goes back runs around the boxes.
   The links of one outlet share a trunk until they part, and the links to a busy
   inlet share one after they meet.

Boxes can be in bands (the execution contexts): a band is a row over all
columns, so the left-to-right order holds in the whole drawing.
"""

from __future__ import annotations

from bisect import bisect_right, insort
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

GAP_MARGIN = 34  # from a box to the first track: room for the symbol of a port
TRACK = 11
BOX_SEP = 26
LINE_SEP = 12
_SWEEPS = 10


@dataclass(frozen=True)
class Box:
    id: str
    width: int
    height: int
    band: str = ""
    inlets: dict[str, int] = field(default_factory=dict)  # port -> y in the box
    outlets: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class Link:
    source: str
    outlet: str
    target: str
    inlet: str


@dataclass(frozen=True)
class Placed:
    x: int
    y: int
    width: int
    height: int


@dataclass(frozen=True)
class Layout:
    boxes: dict[str, Placed]
    routes: list[list[tuple[int, int]]]  # one for each link, corners only
    meets: list[bool]  # for each link: it shares the trunk of its inlet, not of its outlet
    bands: dict[str, tuple[int, int]]  # band -> (y, height)
    width: int
    height: int


@dataclass
class _Item:
    """A box in a column, or the place where a trunk passes a column."""

    key: str
    layer: int
    band: int
    height: int
    box: Box | None = None
    y: float = 0.0


@dataclass
class _Net:
    """The part of a trunk in one gap: where it touches the two sides."""

    lefts: list[tuple[str, int]] = field(default_factory=list)  # (item, y in the item)
    rights: list[tuple[str, int]] = field(default_factory=list)
    x: int = 0


def layered(boxes: Sequence[Box], links: Sequence[Link], bands: Sequence[str] = ("",),
            *, band_top: int = 0, band_gap: int = 0) -> Layout:
    """`band_top` is the room for the title of a band, `band_gap` is between two."""
    if not boxes:
        return Layout({}, [], [], {}, 0, 0)
    by_id = {b.id: b for b in boxes}
    band_of = {name: i for i, name in enumerate(bands)}
    layer = _layers(by_id, links)
    items, nets, chains = _chains(by_id, band_of, layer, links)
    count = max(layer.values()) + 1
    columns = _rows(items, nets, count, links, by_id)
    spans = _heights(items, nets, columns, len(bands), band_top, band_gap)
    x_of, widths, width = _tracks(items, nets, columns, count)

    placed = {b.id: Placed(x_of[layer[b.id]], round(items[b.id].y), widths[layer[b.id]], b.height)
              for b in boxes}
    routes = [_route(link, chains[i], items, nets, placed, by_id) for i, link in enumerate(links)]
    return Layout(placed, routes, [c[0][1].endswith("\0=") for c in chains],
                  {name: spans[i] for name, i in band_of.items()}, width,
                  max(y + h for y, h in spans))


# ------------------------------------------------------------------ order and columns


def _sequence(ids: Iterable[str], pairs: set[tuple[str, str]]) -> list[str]:
    """The greedy order of Eades, Lin and Smyth: few links go against it. The
    boxes that nobody uses come first, the ones that use nobody come last, and in
    a cycle the box with the most outgoing links for its incoming ones comes first."""
    out: dict[str, set[str]] = {i: set() for i in sorted(ids)}
    into: dict[str, set[str]] = {i: set() for i in out}
    for a, b in pairs:
        out[a].add(b)
        into[b].add(a)
    head: list[str] = []
    tail: list[str] = []

    def take(v: str) -> None:
        for w in out.pop(v):
            into[w].discard(v)
        for w in into.pop(v):
            out[w].discard(v)

    while out:
        sinks = [v for v in out if not out[v]]
        for v in sinks:
            take(v)
        tail.extend(reversed(sinks))
        sources = [v for v in out if not into[v]]
        for v in sources:
            take(v)
        head.extend(sources)
        if out and not sinks and not sources:
            v = max(out, key=lambda v: len(out[v]) - len(into[v]))  # the first by id, when equal
            take(v)
            head.append(v)
    return head + tail[::-1]


def _layers(boxes: dict[str, Box], links: Sequence[Link]) -> dict[str, int]:
    pairs = {(e.source, e.target) for e in links if e.source != e.target}
    sequence = _sequence(boxes, pairs)
    rank = {v: i for i, v in enumerate(sequence)}
    before: dict[str, list[str]] = {v: [] for v in boxes}
    after: dict[str, list[str]] = {v: [] for v in boxes}
    for a, b in sorted(pairs):
        if rank[a] < rank[b]:
            before[b].append(a)
            after[a].append(b)

    longest: dict[str, int] = {}
    for v in sequence:
        longest[v] = max((longest[u] + 1 for u in before[v]), default=0)
    # A column has room for about the height of a drawing of 3 by 2.
    room: dict[str, float] = {}
    for box in boxes.values():
        room[box.band] = room.get(box.band, 0) + (box.width + 120) * (box.height + BOX_SEP)
    room = {k: max(620.0, (area / 1.5) ** 0.5 * 1.25) for k, area in room.items()}
    used: dict[tuple[str, int], int] = {}

    def fits(v: str, at: int) -> bool:
        b = boxes[v]
        have = used.get((b.band, at), 0)
        return not have or have + b.height + BOX_SEP <= room[b.band]

    def put(v: str, at: int, sign: int = 1) -> None:
        key = (boxes[v].band, at)
        used[key] = used.get(key, 0) + sign * (boxes[v].height + BOX_SEP)

    layer: dict[str, int] = {}
    # The boxes with the most links keep their column; the others can spill.
    for v in sorted(boxes, key=lambda v: (longest[v], -len(after[v]), -len(before[v]), v)):
        at = max((layer[u] + 1 for u in before[v]), default=0)
        while not fits(v, at):
            at += 1
        layer[v] = at
        put(v, at)
    # A box that more boxes use it than it is used by goes next to what it uses.
    for v in reversed(sequence):
        if after[v] and len(after[v]) >= len(before[v]):
            at = min(layer[w] for w in after[v]) - 1
            while at > layer[v] and not fits(v, at):
                at -= 1
            if at > layer[v]:
                put(v, layer[v], -1)
                layer[v] = at
                put(v, at)
    order = {old: new for new, old in enumerate(sorted(set(layer.values())))}
    return {v: order[at] for v, at in layer.items()}


# ------------------------------------------------------------------ trunks


def _chains(boxes: dict[str, Box], band_of: dict[str, int], layer: dict[str, int],
            links: Sequence[Link],
            ) -> tuple[dict[str, _Item], dict[tuple[int, str], _Net], list[list[tuple[int, str]]]]:
    """The items of each column, and the trunks of each gap. Gap `n` is left of
    column `n`. Gives for each link the gaps that it passes, in order."""
    items = {b.id: _Item(b.id, layer[b.id], band_of[b.band], b.height, b) for b in boxes.values()}
    nets: dict[tuple[int, str], _Net] = {}
    chains: list[list[tuple[int, str]]] = []

    def net(gap: int, key: str) -> _Net:
        return nets.setdefault((gap, key), _Net())

    def passing(key: str, at: int, band: int) -> str:
        name = f"{key}\0{at}"
        if name not in items:
            items[name] = _Item(name, at, band, 0)
        return name

    def join(side: list[tuple[str, int]], end: tuple[str, int]) -> None:
        if end not in side:
            side.append(end)

    fan_out: dict[tuple[str, str], int] = {}
    fan_in: dict[tuple[str, str], int] = {}
    for e in links:
        if layer[e.target] > layer[e.source]:
            fan_out[(e.source, e.outlet)] = fan_out.get((e.source, e.outlet), 0) + 1
            fan_in[(e.target, e.inlet)] = fan_in.get((e.target, e.inlet), 0) + 1

    for e in links:
        a, b = layer[e.source], layer[e.target]
        meet = fan_in.get((e.target, e.inlet), 0)
        if b > a and meet > 2 and meet > fan_out[(e.source, e.outlet)]:
            # Many use this inlet: one trunk collects them, column by column.
            trunk, band = f"{e.target}\0{e.inlet}\0=", items[e.target].band
            here = net(a + 1, trunk)
            join(here.lefts, (e.source, boxes[e.source].outlets[e.outlet]))
            chain = [(a + 1, trunk)]
            for at in range(a + 1, b):
                p = passing(trunk, at, band)
                join(here.rights, (p, 0))
                here = net(at + 1, trunk)
                join(here.lefts, (p, 0))
                chain.append((at + 1, trunk))
            join(here.rights, (e.target, boxes[e.target].inlets[e.inlet]))
            chains.append(chain)
            continue
        band = items[e.source].band
        trunk = f"{e.source}\0{e.outlet}"
        inlet = (e.target, boxes[e.target].inlets[e.inlet])
        first = net(a + 1, trunk)
        join(first.lefts, (e.source, boxes[e.source].outlets[e.outlet]))
        chain = [(a + 1, trunk)]
        if b > a:
            here = first
            for at in range(a + 1, b):
                p = passing(f"{trunk}\0>", at, band)
                join(here.rights, (p, 0))
                here = net(at + 1, trunk)
                join(here.lefts, (p, 0))
                chain.append((at + 1, trunk))
            join(here.rights, inlet)
        else:
            back = f"{trunk}\0<"
            p = passing(back, a, band)
            join(first.lefts, (p, 0))
            here = net(a, back)
            join(here.rights, (p, 0))
            chain.append((a, back))
            for at in range(a - 1, b - 1, -1):
                p = passing(back, at, band)
                join(here.lefts, (p, 0))
                here = net(at, back)
                join(here.rights, (p, 0))
                chain.append((at, back))
            join(here.rights, inlet)
        chains.append(chain)
    return items, nets, chains


# ------------------------------------------------------------------ rows


def _rows(items: dict[str, _Item], nets: dict[tuple[int, str], _Net], count: int,
          links: Sequence[Link], boxes: dict[str, Box]) -> list[list[str]]:
    # (left item, y, right item, y) for each pair that a trunk joins, by gap.
    pairs: dict[int, list[tuple[str, int, str, int]]] = {}
    beside: dict[str, list[str]] = {}  # a passing trunk that turns around next to a box
    for (gap, _), n in nets.items():
        for left, ly in n.lefts:
            pairs.setdefault(gap, []).extend((left, ly, right, ry) for right, ry in n.rights)
        for side in (n.lefts, n.rights):
            for p, _y in side:
                if items[p].box is None and len(side) > 1:
                    beside.setdefault(p, []).extend(q for q, _ in side if items[q].box is not None)

    near: dict[str, dict[int, list[tuple[str, float]]]] = {k: {-1: [], 1: []} for k in items}
    for group in pairs.values():
        for left, ly, right, ry in group:
            near[left][1].append((right, _share(items[right], ry)))
            near[right][-1].append((left, _share(items[left], ly)))

    # The first order: what belongs together is together, the largest group first.
    group_of = _groups(boxes, links)
    owner = {k: k.split("\0", 1)[0] for k in items}
    columns: list[list[str]] = [[] for _ in range(count)]
    for k in sorted(items, key=lambda k: (items[k].band, group_of[owner[k]], owner[k], k)):
        columns[items[k].layer].append(k)

    index: dict[str, int] = {}

    def number(column: list[str]) -> None:
        for i, k in enumerate(column):
            index[k] = i

    def crossings() -> int:
        total = 0
        for group in pairs.values():
            ends = sorted((index[a] + _share(items[a], ay), index[b] + _share(items[b], by))
                          for a, ay, b, by in group)
            seen: list[float] = []
            for _, r in ends:
                total += len(seen) - bisect_right(seen, r)
                insort(seen, r)
        return total

    for c in columns:
        number(c)
    best, fewest = [list(c) for c in columns], crossings()
    for sweep in range(_SWEEPS):
        way = -1 if sweep % 2 == 0 else 1
        for at in (range(count) if way == -1 else range(count - 1, -1, -1)):
            wish: dict[str, float] = {}
            for k in columns[at]:
                ends = [index[o] + s for o, s in near[k][way]]
                if not ends and k in beside:
                    ends = [index[o] + 0.5 for o in beside[k]]
                    wish[k] = sum(ends) / len(ends)
                    continue
                wish[k] = sum(ends) / len(ends) if ends else float(index[k])
            columns[at].sort(key=lambda k: (items[k].band, wish[k], index[k]))
            number(columns[at])
        now = crossings()
        if now < fewest:
            best, fewest = [list(c) for c in columns], now
    return best


def _share(item: _Item, y: int) -> float:
    """The place of a port in its box, from 0 to 1."""
    return y / item.height if item.height else 0.5


def _groups(boxes: dict[str, Box], links: Sequence[Link]) -> dict[str, int]:
    root = {b: b for b in boxes}

    def find(v: str) -> str:
        while root[v] != v:
            root[v] = root[root[v]]
            v = root[v]
        return v

    for e in links:
        a, b = sorted((find(e.source), find(e.target)))
        root[b] = a
    size: dict[str, int] = {}
    for v in boxes:
        size[find(v)] = size.get(find(v), 0) + 1
    order = {r: i for i, r in enumerate(sorted(size, key=lambda r: (-size[r], r)))}
    return {v: order[find(v)] for v in boxes}


# ------------------------------------------------------------------ heights


def _heights(items: dict[str, _Item], nets: dict[tuple[int, str], _Net], columns: list[list[str]],
             bands: int, band_top: int, band_gap: int) -> list[tuple[int, int]]:
    near: dict[str, dict[int, list[tuple[str, int, float]]]] = {k: {-1: [], 1: []} for k in items}
    for n in nets.values():
        for left, ly in n.lefts:
            for right, ry in n.rights:
                a, b = items[left], items[right]
                if a.band != b.band:
                    continue
                w = 1.0 + (2.0 if a.box is None else 0.0) + (2.0 if b.box is None else 0.0)
                near[left][1].append((right, ry - ly, w))
                near[right][-1].append((left, ly - ry, w))
    spans: list[tuple[int, int]] = []
    top = 0
    for band in range(bands):
        cols = [[items[k] for k in c if items[k].band == band] for c in columns]
        for col in cols:
            y = 0.0
            for prev, it in zip([None, *col], col, strict=False):
                y = 0.0 if prev is None else prev.y + _apart(prev, it)
                it.y = y
        for turn in range(30):
            sides = ((-1,), (1,), (-1,), (1,))[turn] if turn < 4 else (-1, 1)
            for col in cols if turn % 2 == 0 else reversed(cols):
                _settle(col, near, items, sides)
        for col in cols:
            _align(col, near, items)
        flat = [it for col in cols for it in col]
        low = min((it.y for it in flat), default=0.0)
        start = top + band_top
        for it in flat:
            it.y = round(it.y - low) + start
        end = max((round(it.y) + it.height for it in flat), default=start)
        bottom = band_gap // 2 if band_top else 0
        spans.append((top, end + bottom - top))
        top = end + bottom + band_gap
    return spans


def _apart(a: _Item, b: _Item) -> float:
    if a.box is not None and b.box is not None:
        return a.height + BOX_SEP
    if a.box is None and b.box is None:
        return LINE_SEP
    return a.height + 18


def _settle(col: list[_Item], near: dict[str, dict[int, list[tuple[str, int, float]]]],
            items: dict[str, _Item], sides: tuple[int, ...]) -> None:
    """Move a column as near as possible to what each item wants (least squares),
    in the same order and with the space between them."""
    blocks: list[tuple[float, float, int]] = []  # (sum of weight * place, weight, items)
    offsets: list[float] = []
    off = 0.0
    for i, it in enumerate(col):
        if i:
            off += _apart(col[i - 1], it)
        offsets.append(off)
        ends = [(items[o].y + d, w) for s in sides for o, d, w in near[it.key][s]]
        weight = sum(w for _, w in ends)
        want = sum(y * w for y, w in ends) / weight if weight else it.y
        weight = weight or 0.05
        total, n = (want - off) * weight, 1
        while blocks and blocks[-1][0] / blocks[-1][1] > total / weight:
            t, w, m = blocks.pop()
            total, weight, n = total + t, weight + w, n + m
        blocks.append((total, weight, n))
    i = 0
    for total, weight, n in blocks:
        for _ in range(n):
            col[i].y = total / weight + offsets[i]
            i += 1


def _align(col: list[_Item], near: dict[str, dict[int, list[tuple[str, int, float]]]],
           items: dict[str, _Item]) -> None:
    """Make an almost straight line straight: move an item by a few pixels, when it has
    no straight line yet and the space allows it."""
    for i, it in enumerate(col):
        it.y = round(it.y)
        off = [items[o].y + d - it.y for o, d, _ in near[it.key][-1]]
        small = [d for d in off if 0 < abs(d) < 9]
        if not small or 0 in off:
            continue
        to = it.y + min(small, key=abs)
        above = i == 0 or to - col[i - 1].y >= _apart(col[i - 1], it) - 8
        below = i + 1 == len(col) or col[i + 1].y - to >= _apart(it, col[i + 1]) - 8
        if above and below:
            it.y = to


# ------------------------------------------------------------------ tracks and routes


def _tracks(items: dict[str, _Item], nets: dict[tuple[int, str], _Net], columns: list[list[str]],
            count: int) -> tuple[list[int], list[int], int]:
    """The x of each column, and the x where each trunk goes up or down."""
    widths = [max((it.box.width for k in columns[at] if (it := items[k]).box), default=0)
              for at in range(count)]
    x_of: list[int] = []
    x = 0
    for gap in range(count + 1):
        turning: list[tuple[_Net, list[int], list[int]]] = []
        for key in sorted(k for g, k in nets if g == gap):
            n = nets[(gap, key)]
            ls = [round(items[k].y) + y for k, y in n.lefts]
            rs = [round(items[k].y) + y for k, y in n.rights]
            if len({*ls, *rs}) > 1:
                turning.append((n, ls, rs))
        placed = _pack(turning)
        tracks = max(placed, default=-1) + 1
        outer = gap in (0, count)
        first = x + (0 if gap == 0 else GAP_MARGIN)
        for (n, _, _), t in zip(turning, placed, strict=True):
            n.x = first + t * TRACK
        x = first + max(tracks - 1, 0) * TRACK + (0 if gap == count else GAP_MARGIN)
        if outer and not tracks:
            x = 0 if gap == 0 else x - GAP_MARGIN
        if gap < count:
            x_of.append(x)
            x += widths[gap]
    return x_of, widths, x


def _pack(nets: list[tuple[_Net, list[int], list[int]]]) -> list[int]:
    """A track for each trunk of a gap: few crossings, and no two trunks on top
    of each other."""
    spans = [(min(ls + rs), max(ls + rs)) for _, ls, rs in nets]

    def cost(a: int, b: int) -> int:
        """Of trunk `a` left of trunk `b`."""
        (_, _, rights), (_, lefts, _) = nets[a], nets[b]
        (alo, ahi), (blo, bhi) = spans[a], spans[b]
        got = sum(blo < y < bhi for y in rights) + sum(alo < y < ahi for y in lefts)
        # The end of one and the start of the other at one height look like one line.
        return got + 50 * sum(abs(y - z) < 4 for y in rights for z in lefts)

    order: list[int] = []
    for i in sorted(range(len(nets)), key=lambda i: (spans[i][0] - spans[i][1], spans[i][0], i)):
        # Try each place: `now` is the cost with `i` before order[place:].
        now = sum(cost(i, o) for o in order)
        best, at = now, 0
        for place, o in enumerate(order, 1):
            now += cost(o, i) - cost(i, o)
            if now < best:
                best, at = now, place
        order.insert(at, i)
    track = [0] * len(nets)
    for n, i in enumerate(order):
        for o in order[:n]:
            if spans[o][0] - 4 < spans[i][1] and spans[i][0] - 4 < spans[o][1]:
                track[i] = max(track[i], track[o] + 1)
    return track


def _route(link: Link, chain: list[tuple[int, str]], items: dict[str, _Item],
           nets: dict[tuple[int, str], _Net], placed: dict[str, Placed],
           boxes: dict[str, Box]) -> list[tuple[int, int]]:
    a, b = placed[link.source], placed[link.target]
    y = a.y + boxes[link.source].outlets[link.outlet]
    end = (b.x, b.y + boxes[link.target].inlets[link.inlet])
    points = [(a.x + a.width, y)]
    for i, key in enumerate(chain):
        if i + 1 < len(chain):
            # The next column that the trunk passes: it is in this gap and in the next.
            here, after = nets[key], nets[chain[i + 1]]
            sides = {k for k, _ in here.lefts + here.rights} & {k for k, _ in after.lefts + after.rights}
            to = round(next(items[k].y for k in sorted(sides) if items[k].box is None))
        else:
            to = end[1]
        if to != y:
            points += [(nets[key].x, y), (nets[key].x, to)]
            y = to
    return [*points, end]


__all__ = ["Box", "Layout", "Link", "Placed", "layered"]
