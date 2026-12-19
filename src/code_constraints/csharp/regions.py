"""The statements that a tagged region covers, for activities and sequences."""

from __future__ import annotations

from tree_sitter import Node

_BODY_HOLDERS = {
    "method_declaration",
    "constructor_declaration",
    "local_function_statement",
    "destructor_declaration",
}


def statements_in_range(root: Node, start: int, end: int) -> list[Node]:
    """The statements whose first line is strictly between the tag lines.

    They come from one block: the body of the innermost method that holds the
    region, or a block inside that body (a region in a `while` body).
    """
    best: list[Node] = []
    best_start = -1
    stack: list[Node] = [root]
    while stack:
        node = stack.pop()
        if node.type in _BODY_HOLDERS:
            body = node.child_by_field_name("body")
            def_line = node.start_point[0] + 1
            if (
                body is not None
                and body.type == "block"
                and best_start < def_line < start <= body.end_point[0] + 1
            ):
                found = _in_block(body, start, end)
                if found:
                    best, best_start = found, def_line
        stack.extend(node.children)
    return best


def _in_block(block: Node, start: int, end: int) -> list[Node]:
    direct = [
        c for c in block.named_children
        if c.type != "comment" and start < c.start_point[0] + 1 < end
    ]
    return direct or _nested(block, start, end)


def _nested(node: Node, start: int, end: int) -> list[Node]:
    for child in node.named_children:
        if child.type in _BODY_HOLDERS:
            continue
        if not child.start_point[0] + 1 < start <= child.end_point[0] + 1:
            continue
        is_block = child.type in ("block", "switch_section")
        found = (_in_block if is_block else _nested)(child, start, end)
        if found:
            return found
    return []
