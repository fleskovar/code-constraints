// Activity and sequence diagrams from tagged Python regions
// (`python/activity.py`, `python/sequence.py`).
package lang_python

import "core:fmt"
import "core:strings"
import "cdec:core"

// A statement as the AST sees it: a real node, or an `elif` (an `If` in the
// `orelse` of the one before it).
Stmt :: struct {
	node: Node,
	elif: bool,
	rest: []Node, // for an elif: the clauses after it
}

stmts_of_block :: proc(block: Node) -> [dynamic]Stmt {
	out: [dynamic]Stmt
	if core.node_is_null(block) do return out
	for c in core.named_children(block) do if type_of(c) != "comment" do append(&out, Stmt{node = c})
	return out
}

// The parts of an If (`if_statement` or an elif).
If_View :: struct {
	test:   Node,
	body:   [dynamic]Stmt,
	orelse: [dynamic]Stmt,
}

if_view :: proc(s: Stmt) -> If_View {
	v: If_View
	alts: [dynamic]Node
	if s.elif {
		v.test = core.field(s.node, "condition")
		v.body = stmts_of_block(core.field(s.node, "consequence"))
		for r in s.rest do append(&alts, r)
	} else {
		v.test = core.field(s.node, "condition")
		v.body = stmts_of_block(core.field(s.node, "consequence"))
		alts = if_alternatives(s.node)
	}
	if len(alts) > 0 {
		if type_of(alts[0]) == "elif_clause" {
			append(&v.orelse, Stmt{node = alts[0], elif = true, rest = alts[1:]})
		} else {
			v.orelse = stmts_of_block(core.field(alts[0], "body"))
		}
	}
	return v
}

is_if :: proc(s: Stmt) -> bool {return s.elif || type_of(s.node) == "if_statement"}

// The statements that a tagged region covers (`python/regions.py`): from the
// innermost function that holds the region, or a block inside its body (a
// region in a `while` body), or the module statements in the range.
@(private = "file")
statements_in_range :: proc(root: Node, start, end: int) -> [dynamic]Stmt {
	best: [dynamic]Stmt
	best_start := -1
	for a in ast_walk(Ast{node = root}) {
		if a.kind != .Node do continue
		fn := a.node
		// In the walk a decorated function is its `decorated_definition`.
		if type_of(fn) == "decorated_definition" do fn = core.field(fn, "definition")
		if core.node_is_null(fn) || type_of(fn) != "function_definition" do continue
		block := core.field(fn, "body")
		body := stmts_of_block(block)
		if len(body) == 0 do continue
		f_start := core.start_line(fn)
		if !(f_start < start && end_line(body[len(body) - 1].node) >= start) do continue
		// The latest start is the innermost function. On a tie, the last found.
		if f_start < best_start do continue
		if stmts := in_block(block, start, end); len(stmts) > 0 {
			best = stmts
			best_start = f_start
		}
	}
	if best_start >= 0 do return best
	return direct_in_range(root, start, end)
}

@(private = "file")
direct_in_range :: proc(block: Node, start, end: int) -> [dynamic]Stmt {
	out: [dynamic]Stmt
	for s in stmts_of_block(block) {
		l := core.start_line(s.node)
		if start < l && l < end do append(&out, s)
	}
	return out
}

@(private = "file")
in_block :: proc(block: Node, start, end: int) -> [dynamic]Stmt {
	direct := direct_in_range(block, start, end)
	if len(direct) > 0 do return direct
	return nested(block, start, end)
}

@(private = "file")
nested :: proc(node: Node, start, end: int) -> [dynamic]Stmt {
	for c in core.named_children(node) {
		switch type_of(c) {
		case "function_definition", "class_definition", "decorated_definition":
			continue
		}
		// A comment before the first statement is outside the block node, so a
		// block can start after the tag. The block of a `match` holds cases.
		is_block := type_of(c) == "block" && type_of(node) != "match_statement"
		if !(core.start_line(c) < start || type_of(c) == "block") || end_line(c) < start do continue
		found := in_block(c, start, end) if is_block else nested(c, start, end)
		if len(found) > 0 do return found
	}
	return {}
}

@(private = "file")
first_line :: proc(t: string) -> string {
	s := strings.trim_space(t)
	for line in strings.split_lines(s) do if strings.trim_space(line) != "" do return line
	return s
}

@(private = "file")
statement_label :: proc(s: Node, src: string) -> string {
	first := first_line(unparse_statement(s, src))
	cut, truncated := core.truncate_runes(first, 60)
	return strings.concatenate({cut, "…"}) if truncated else cut
}

// Calls of a statement in `ast.walk` order.
@(private = "file")
walk_calls :: proc(s: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for a in ast_walk(Ast{node = s}) do if a.kind == .Node && type_of(a.node) == "call" do append(&out, a.node)
	return out
}

// ---------- activities ----------

@(private = "file")
Builder :: struct {
	nodes:    [dynamic]core.Activity_Node,
	edges:    [dynamic]core.Activity_Edge,
	counter:  int,
	last:     string,
	has_last: bool,
	src:      string,
}

@(private = "file")
new_id :: proc(b: ^Builder, prefix: string) -> string {
	b.counter += 1
	return fmt.aprintf("%s%d", prefix, b.counter)
}

@(private = "file")
add_node :: proc(b: ^Builder, n: core.Activity_Node) {
	append(&b.nodes, n)
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = n.id})
	b.last, b.has_last = n.id, true
}

@(private = "file")
action :: proc(b: ^Builder, label: string) {
	add_node(b, core.Activity_Node{id = new_id(b, "a"), kind = "action", label = label})
}

build_activity :: proc(tag: core.Tag_Instance, root: Node, src, file: string) -> ^core.Activity {
	if tag.name == "" do return nil
	gran, _ := core.str_map_get(tag.attributes, "granularity")
	if gran != "control-flow" && gran != "statement" && gran != "calls" do gran = "control-flow"
	body := statements_in_range(root, tag.start_line, tag.end_line)
	if len(body) == 0 do return nil
	b := Builder{src = src}
	add_node(&b, core.Activity_Node{id = new_id(&b, "init"), kind = "initial"})
	switch gran {
	case "statement":
		for s in body do action(&b, statement_label(s.node, src))
	case "calls":
		for s in body {
			for c in walk_calls(s.node) {
				cut, _ := core.truncate_runes(unparse(c, src), 60)
				action(&b, cut)
			}
		}
	case:
		for s in body do handle_stmt(&b, s)
	}
	add_node(&b, core.Activity_Node{id = new_id(&b, "final"), kind = "final"})
	act := new(core.Activity)
	act.name = tag.name
	act.nodes = b.nodes
	act.edges = b.edges
	act.granularity = gran
	act.location = core.Source_Location{file = file, start_line = tag.start_line, end_line = tag.end_line}
	return act
}

@(private = "file")
handle_stmt :: proc(b: ^Builder, s: Stmt) {
	if is_if(s) {
		handle_if(b, if_view(s))
		return
	}
	n := s.node
	switch type_of(n) {
	case "for_statement", "while_statement":
		handle_loop(b, n)
	case "try_statement":
		action(b, "try")
		for c in core.named_children(n) {
			t := type_of(c)
			if t != "except_clause" && t != "except_group_clause" do continue
			exc := "*"
			kids: [dynamic]Node
			for k in core.named_children(c) do if type_of(k) != "comment" do append(&kids, k)
			if len(kids) > 0 && type_of(kids[0]) != "block" {
				e := kids[0]
				if type_of(e) == "as_pattern" && core.named_child_count(e) > 0 do e = core.named_child(e, 0)
				exc = unparse(e, b.src)
			}
			action(b, fmt.aprintf("except %s", exc))
		}
	case "return_statement":
		value := unparse(core.named_child(n, 0), b.src) if core.named_child_count(n) > 0 else ""
		action(b, strings.trim_space(fmt.aprintf("return %s", value)))
	case "raise_statement":
		value := unparse(core.named_child(n, 0), b.src) if core.named_child_count(n) > 0 else ""
		action(b, strings.trim_space(fmt.aprintf("raise %s", value)))
	case:
		action(b, statement_label(n, b.src))
	}
}

@(private = "file")
handle_if :: proc(b: ^Builder, v: If_View) {
	decision := new_id(b, "d")
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = decision})
	append(&b.nodes, core.Activity_Node{id = decision, kind = "decision", label = unparse(v.test, b.src)})
	merge := new_id(b, "m")
	b.last, b.has_last = decision, true
	prev := len(b.edges)
	for s in v.body do handle_stmt(b, s)
	if len(b.edges) > prev do b.edges[prev].guard = "yes"
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = merge})
	b.last, b.has_last = decision, true
	prev = len(b.edges)
	for s in v.orelse do handle_stmt(b, s)
	if len(v.orelse) == 0 {
		append(&b.edges, core.Activity_Edge{source = decision, target = merge, guard = "no"})
	} else {
		if len(b.edges) > prev do b.edges[prev].guard = "no"
		if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = merge})
	}
	append(&b.nodes, core.Activity_Node{id = merge, kind = "merge"})
	b.last, b.has_last = merge, true
}

@(private = "file")
handle_loop :: proc(b: ^Builder, n: Node) {
	label := ""
	if type_of(n) == "for_statement" {
		label = fmt.aprintf("for %s in %s", unparse(core.field(n, "left"), b.src), unparse(core.field(n, "right"), b.src))
	} else {
		label = fmt.aprintf("while %s", unparse(core.field(n, "condition"), b.src))
	}
	decision := new_id(b, "d")
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = decision})
	append(&b.nodes, core.Activity_Node{id = decision, kind = "decision", label = label})
	merge := new_id(b, "m")
	b.last, b.has_last = decision, true
	prev := len(b.edges)
	for s in stmts_of_block(core.field(n, "body")) do handle_stmt(b, s)
	if len(b.edges) > prev do b.edges[prev].guard = "loop"
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = decision})
	append(&b.edges, core.Activity_Edge{source = decision, target = merge, guard = "exit"})
	append(&b.nodes, core.Activity_Node{id = merge, kind = "merge"})
	b.last, b.has_last = merge, true
}

// ---------- sequences ----------

@(private = "file")
Seq_State :: struct {
	root:      string,
	src:       string,
	lifelines: [dynamic]core.Lifeline,
	messages:  [dynamic]core.Message,
	fragments: [dynamic]core.Fragment,
}

@(private = "file")
ensure_lifeline :: proc(s: ^Seq_State, name: string) {
	for l in s.lifelines do if l.name == name do return
	append(&s.lifelines, core.Lifeline{name = name, represents = name})
}

build_sequence :: proc(tag: core.Tag_Instance, root: Node, src, file: string) -> ^core.Sequence {
	if tag.name == "" do return nil
	root_name, has_root := core.str_map_get(tag.attributes, "root")
	if !has_root do root_name = "self"
	stmts := statements_in_range(root, tag.start_line, tag.end_line)
	if len(stmts) == 0 do return nil
	st := Seq_State{root = root_name, src = src}
	ensure_lifeline(&st, root_name)
	emit_messages(stmts[:], {}, &st)
	seq := new(core.Sequence)
	seq.name = tag.name
	seq.lifelines = st.lifelines
	seq.messages = st.messages
	seq.fragments = st.fragments
	seq.location = core.Source_Location{file = file, start_line = tag.start_line, end_line = tag.end_line}
	return seq
}

@(private = "file")
emit_messages :: proc(stmts: []Stmt, guards: []string, st: ^Seq_State) {
	guard := strings.join(guards, " and ")
	for s in stmts {
		if is_if(s) {
			emit_if(if_view(s), guards, st)
			continue
		}
		n := s.node
		switch type_of(n) {
		case "for_statement", "while_statement":
			emit_loop(n, guards, st)
			continue
		case "with_statement", "try_statement", "match_statement":
			emit_blocks(n, guards, st)
			continue
		}
		inner := n
		if type_of(n) == "expression_statement" && core.named_child_count(n) == 1 do inner = core.named_child(n, 0)
		switch type_of(inner) {
		case "return_statement":
			value: Node
			has_value := core.named_child_count(inner) > 0
			if has_value {
				value = core.named_child(inner, 0)
				emit_calls_in(value, guard, st, "")
			}
			value_text := unparse(value, st.src) if has_value else ""
			label := fmt.aprintf("return %s", value_text) if value_text != "" else "return"
			append(&st.messages, core.Message{sender = st.root, receiver = st.root, label = label, is_return = true, guard = guard})
		case "assignment":
			targets, value, annotation := assignment_parts(inner)
			target := ""
			if !core.node_is_null(annotation) {
				if type_of(unwrap(targets[0])) == "identifier" do target = text(unwrap(targets[0]), st.src)
				if !core.node_is_null(value) do emit_calls_in(value, guard, st, target)
			} else {
				if len(targets) == 1 && type_of(unwrap(targets[0])) == "identifier" do target = text(unwrap(targets[0]), st.src)
				if !core.node_is_null(value) do emit_calls_in(value, guard, st, target)
			}
		case:
			emit_calls_in(n, guard, st, "")
		}
	}
}

@(private = "file")
with_guard :: proc(guards: []string, g: string) -> []string {
	out: [dynamic]string
	for x in guards do append(&out, x)
	append(&out, g)
	return out[:]
}

// A statement with blocks and no fragment of its own, in source order.
@(private = "file")
emit_blocks :: proc(n: Node, guards: []string, st: ^Seq_State) {
	for c in core.named_children(n) {
		switch type_of(c) {
		case "block":
			// The block of a `match` holds its cases and no statement.
			if type_of(n) == "match_statement" {
				emit_blocks(c, guards, st)
			} else {
				emit_messages(stmts_of_block(c)[:], guards, st)
			}
		case "except_clause", "except_group_clause", "else_clause", "finally_clause", "case_clause":
			emit_blocks(c, guards, st)
		case:
			emit_calls_in(c, strings.join(guards, " and "), st, "")
		}
	}
}

@(private = "file")
emit_loop :: proc(n: Node, guards: []string, st: ^Seq_State) {
	guard := strings.join(guards, " and ")
	label := ""
	start := len(st.messages)
	if type_of(n) == "while_statement" {
		label = fmt.aprintf("while %s", unparse(core.field(n, "condition"), st.src))
		emit_calls_in(core.field(n, "condition"), guard, st, "")
	} else {
		label = fmt.aprintf("for %s in %s", unparse(core.field(n, "left"), st.src), unparse(core.field(n, "right"), st.src))
		emit_calls_in(core.field(n, "right"), guard, st, "")
		start = len(st.messages)
	}
	emit_messages(stmts_of_block(core.field(n, "body"))[:], guards, st)
	last := len(st.messages) - 1
	if last >= start do append(&st.fragments, core.Fragment{kind = "loop", label = label, start_row = start, end_row = last})
	if alt := core.field(n, "alternative"); !core.node_is_null(alt) do emit_messages(stmts_of_block(core.field(alt, "body"))[:], guards, st)
}

@(private = "file")
emit_if :: proc(v: If_View, guards: []string, st: ^Seq_State) {
	cond := unparse(v.test, st.src)
	emit_calls_in(v.test, strings.join(guards, " and "), st, "")
	body_start := len(st.messages)
	emit_messages(v.body[:], with_guard(guards, cond), st)
	body_end := len(st.messages) - 1
	if body_end >= body_start do append(&st.fragments, core.Fragment{kind = "alt" if len(v.orelse) > 0 else "opt", label = cond, start_row = body_start, end_row = body_end})
	if len(v.orelse) > 0 {
		else_start := len(st.messages)
		emit_messages(v.orelse[:], with_guard(guards, fmt.aprintf("not (%s)", cond)), st)
		else_end := len(st.messages) - 1
		if else_end >= else_start do append(&st.fragments, core.Fragment{kind = "alt", label = fmt.aprintf("else (%s is false)", cond), start_row = else_start, end_row = else_end})
	}
}

// Every call inside `n` in evaluation order (post-order); the return of the
// outermost one carries `return_label`.
@(private = "file")
emit_calls_in :: proc(n: Node, guard: string, st: ^Seq_State, return_label: string) {
	calls: [dynamic]Node
	post_order(Ast{node = n}, &calls)
	for c, i in calls {
		rl := return_label if i == len(calls) - 1 else ""
		sender, receiver, label := resolve_call(c, st.src, st.root)
		ensure_lifeline(st, receiver)
		ensure_lifeline(st, sender)
		append(&st.messages, core.Message{sender = sender, receiver = receiver, label = label, guard = guard})
		append(&st.messages, core.Message{sender = receiver, receiver = sender, label = rl, is_return = true, guard = guard})
	}
}

@(private = "file")
post_order :: proc(a: Ast, out: ^[dynamic]Node) {
	for k in ast_kids(a) do post_order(k, out)
	if a.kind == .Node && type_of(a.node) == "call" do append(out, a.node)
}

@(private = "file")
resolve_call :: proc(call: Node, src, root: string) -> (string, string, string) {
	fn := unwrap(core.field(call, "function"))
	switch type_of(fn) {
	case "attribute":
		value := unwrap(core.field(fn, "object"))
		receiver := text(value, src) if type_of(value) == "identifier" else unparse(value, src)
		return root, receiver, fmt.aprintf("%s()", text(core.field(fn, "attribute"), src))
	case "identifier":
		return root, "module", fmt.aprintf("%s()", text(fn, src))
	}
	return root, "module", fmt.aprintf("%s()", unparse(fn, src))
}
