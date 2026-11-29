// Tree-sitter helpers shared by every language package, the canonical
// serialiser behind the lock digests (`core/ts_fingerprint.py`), and the
// `@cdec` comment block above a declaration (`core/annotations.py`).
package core

import "core:fmt"
import "core:slice"
import "core:strings"
import ts "deps:odin-tree-sitter"

Node :: ts.Node

// A parsed file. The tree owns the nodes; it lives as long as the run.
Parsed :: struct {
	tree:   ts.Tree,
	source: string,
	root:   Node,
}

parse_with :: proc(lang: ts.Language, source: string) -> Parsed {
	parser := ts.parser_new()
	defer ts.parser_delete(parser)
	ts.parser_set_language(parser, lang)
	tree := ts.parser_parse_string(parser, source)
	return Parsed{tree = tree, source = source, root = ts.tree_root_node(tree)}
}

node_type :: proc(n: Node) -> string {
	return string(ts.node_type(n))
}

node_text :: proc(n: Node, source: string) -> string {
	if ts.node_is_null(n) do return ""
	return source[ts.node_start_byte(n):ts.node_end_byte(n)]
}

node_is_null :: proc(n: Node) -> bool {return ts.node_is_null(n)}
is_named :: proc(n: Node) -> bool {return ts.node_is_named(n)}
start_line :: proc(n: Node) -> int {return int(ts.node_start_point(n).row) + 1}
end_line :: proc(n: Node) -> int {return int(ts.node_end_point(n).row) + 1}
start_row :: proc(n: Node) -> int {return int(ts.node_start_point(n).row)}
end_row :: proc(n: Node) -> int {return int(ts.node_end_point(n).row)}
start_byte :: proc(n: Node) -> int {return int(ts.node_start_byte(n))}
end_byte :: proc(n: Node) -> int {return int(ts.node_end_byte(n))}
child_count :: proc(n: Node) -> int {return int(ts.node_child_count(n))}
// The node and every node below it.
descendant_count :: proc(n: Node) -> int {return int(ts.node_descendant_count(n))}
named_child_count :: proc(n: Node) -> int {return int(ts.node_named_child_count(n))}
node_parent :: proc(n: Node) -> Node {return ts.node_parent(n)}
prev_sibling :: proc(n: Node) -> Node {return ts.node_prev_sibling(n)}
same_node :: proc(a, b: Node) -> bool {return ts.node_eq(a, b)}

field :: proc(n: Node, name: string) -> Node {
	return ts.node_child_by_field_name(n, name)
}

children :: proc(n: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for i in 0 ..< ts.node_child_count(n) do append(&out, ts.node_child(n, i))
	return out
}

named_children :: proc(n: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for i in 0 ..< ts.node_named_child_count(n) do append(&out, ts.node_named_child(n, i))
	return out
}

named_child :: proc(n: Node, i: int) -> Node {
	return ts.node_named_child(n, u32(i))
}

// The field name of child `i`, or "".
child_field_name :: proc(n: Node, i: int) -> string {
	c := ts.node_field_name_for_child(n, u32(i))
	return "" if c == nil else string(c)
}

// The first child (named or not) of a type.
child_of_type :: proc(n: Node, type: string) -> (Node, bool) {
	for i in 0 ..< ts.node_child_count(n) {
		c := ts.node_child(n, i)
		if node_type(c) == type do return c, true
	}
	return {}, false
}

named_child_of_type :: proc(n: Node, type: string) -> (Node, bool) {
	for i in 0 ..< ts.node_named_child_count(n) {
		c := ts.node_named_child(n, i)
		if node_type(c) == type do return c, true
	}
	return {}, false
}

has_child_type :: proc(n: Node, type: string) -> bool {
	_, ok := child_of_type(n, type)
	return ok
}

// The nodes of a subtree in the order of the Python walks that pop a stack
// (`stack.pop()` then `stack.extend(node.children)`).
stack_walk :: proc(roots: []Node) -> [dynamic]Node {
	out: [dynamic]Node
	stack: [dynamic]Node
	for r in roots do append(&stack, r)
	for len(stack) > 0 {
		n := pop(&stack)
		append(&out, n)
		for c in children(n) do append(&stack, c)
	}
	return out
}

// Capitalised identifiers in a subtree, deduped, in stack-walk order.
upper_identifiers :: proc(roots: []Node, source: string) -> [dynamic]string {
	out: [dynamic]string
	for n in stack_walk(roots) {
		if node_type(n) != "identifier" do continue
		t := node_text(n, source)
		if t != "" && first_is_upper(t) && !contains_str(out[:], t) do append(&out, t)
	}
	return out
}

// ---------- lock digests ----------

Drop_Proc :: #type proc(n: Node, source: string, data: rawptr) -> bool

// `canonical(node)` of core/ts_fingerprint.py: a position-independent string
// that walks anonymous tokens too, so `a + b` and `a - b` differ.
// `empty_space` reproduces the C# serialiser, which writes `(type )` for a
// node whose children were all dropped.
ts_canonical :: proc(n: Node, source: string, drop: Drop_Proc, data: rawptr, empty_space := false) -> string {
	b := strings.builder_make(context.temp_allocator)
	write_canonical(&b, n, source, drop, data, empty_space)
	return strings.clone(strings.to_string(b))
}

@(private = "file")
write_canonical :: proc(b: ^strings.Builder, n: Node, source: string, drop: Drop_Proc, data: rawptr, empty_space: bool) -> bool {
	if drop(n, source, data) do return false
	if child_count(n) == 0 {
		text := strings.trim_space(node_text(n, source))
		strings.write_byte(b, '(')
		if is_named(n) {
			strings.write_string(b, node_type(n))
			strings.write_byte(b, ' ')
		}
		strings.write_string(b, py_repr(text, context.temp_allocator))
		strings.write_byte(b, ')')
		return true
	}
	strings.write_byte(b, '(')
	strings.write_string(b, node_type(n))
	any_part := false
	for c in children(n) {
		mark := strings.builder_len(b^)
		strings.write_byte(b, ' ')
		if write_canonical(b, c, source, drop, data, empty_space) {
			any_part = true
		} else {
			resize(&b.buf, mark)
		}
	}
	if !any_part && empty_space do strings.write_byte(b, ' ')
	strings.write_byte(b, ')')
	return true
}

Member :: struct {
	node:   Node,
	source: string,
}

// One digest over a group of same-named members, independent of their order.
digest_members :: proc(members: []Member, drop: Drop_Proc, data: rawptr) -> string {
	digests: [dynamic]string
	for m in members do append(&digests, sha256_hex(ts_canonical(m.node, m.source, drop, data)))
	slice.sort(digests[:])
	if len(digests) == 1 do return digests[0]
	return sha256_hex(strings.concatenate({"group:", strings.join(digests[:], "|", context.temp_allocator)}))
}

// ---------- @cdec comments ----------

// The `@cdec` tags in the comment block directly above `n`: consecutive
// `comment` siblings on adjacent lines. A blank line detaches a comment.
rules_before_node :: proc(n: Node, source: string) -> [dynamic]Rule_Annotation {
	texts: [dynamic]string
	expected := start_row(n) - 1
	cur := prev_sibling(n)
	for !node_is_null(cur) && node_type(cur) == "comment" {
		if end_row(cur) != expected do break
		append(&texts, node_text(cur, source))
		expected = start_row(cur) - 1
		cur = prev_sibling(cur)
	}
	slice.reverse(texts[:])
	return rules_from_comments(texts[:])
}

comment_is_rule_tag :: proc(n: Node, source: string) -> bool {
	if node_type(n) != "comment" do return false
	_, ok := parse_annotation(node_text(n, source))
	return ok
}

// ---------- receivers ----------

Receiver_Key :: struct {
	pkg:  string,
	name: string,
}

// An insertion-ordered (package, name) -> value index, as a Python dict.
Receiver_Index :: struct($T: typeid) {
	keys:   [dynamic]Receiver_Key,
	values: [dynamic]T,
}

receiver_put :: proc(idx: ^Receiver_Index($T), pkg, name: string, v: T) {
	for k, i in idx.keys {
		if k.pkg == pkg && k.name == name {
			idx.values[i] = v
			return
		}
	}
	append(&idx.keys, Receiver_Key{pkg, name})
	append(&idx.values, v)
}

receiver_resolve :: proc(idx: ^Receiver_Index($T), name, package_qn: string) -> (T, bool) {
	zero: T
	if name == "" do return zero, false
	for k, i in idx.keys do if k.pkg == package_qn && k.name == name do return idx.values[i], true
	found: T
	count := 0
	for k, i in idx.keys {
		if k.name == name {
			found = idx.values[i]
			count += 1
		}
	}
	if count == 1 do return found, true
	return zero, false
}

debug_tree :: proc(n: Node, source: string, depth := 0) {
	for _ in 0 ..< depth do fmt.print("  ")
	fmt.printf("%s%s [%d-%d] %q\n", node_type(n), "" if is_named(n) else " (anon)", start_line(n), end_line(n), node_text(n, source) if child_count(n) == 0 else "")
	for c in children(n) do debug_tree(c, source, depth + 1)
}

// True when the subtree holds a syntax error.
ts_has_error :: proc(n: Node) -> bool {return ts.node_has_error(n)}
