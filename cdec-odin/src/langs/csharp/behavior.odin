// Activity and sequence diagrams from tagged C# regions
// (`csharp/activity.py`, `csharp/sequence.py`).
package lang_csharp

import "core:fmt"
import "core:strings"
import "cdec:core"

@(private = "file")
BODY_HOLDERS :: []string{"method_declaration", "constructor_declaration", "local_function_statement", "destructor_declaration"}

// The statements that a tagged region covers (`csharp/regions.py`): from the
// innermost method that holds the region, or a block inside its body (a region
// in a `while` body).
@(private = "file")
statements_in_range :: proc(root: Node, start, end: int) -> [dynamic]Node {
	best: [dynamic]Node
	best_start := -1
	for node in core.stack_walk({root}) {
		if !core.contains_str(BODY_HOLDERS, type_of(node)) do continue
		body := core.field(node, "body")
		if core.node_is_null(body) || type_of(body) != "block" do continue
		def_line := core.start_line(node)
		if !(best_start < def_line && def_line < start && core.end_line(body) >= start) do continue
		if stmts := in_block(body, start, end); len(stmts) > 0 {
			best = stmts
			best_start = def_line
		}
	}
	return best
}

@(private = "file")
in_block :: proc(block: Node, start, end: int) -> [dynamic]Node {
	direct: [dynamic]Node
	for c in core.named_children(block) {
		l := core.start_line(c)
		if type_of(c) != "comment" && start < l && l < end do append(&direct, c)
	}
	if len(direct) > 0 do return direct
	return nested(block, start, end)
}

@(private = "file")
nested :: proc(node: Node, start, end: int) -> [dynamic]Node {
	for c in core.named_children(node) {
		if core.contains_str(BODY_HOLDERS, type_of(c)) do continue
		if !(core.start_line(c) < start && core.end_line(c) >= start) do continue
		is_block := type_of(c) == "block" || type_of(c) == "switch_section"
		found := in_block(c, start, end) if is_block else nested(c, start, end)
		if len(found) > 0 do return found
	}
	return {}
}

// The first non-blank line, stripped and cut at 60 characters.
short :: proc(t: string, limit := 60) -> string {
	first := t
	for line in strings.split_lines(t) {
		if strings.trim_space(line) != "" {
			first = line
			break
		}
	}
	first = strings.trim_space(first)
	cut, truncated := core.truncate_runes(first, limit)
	return strings.concatenate({cut, "…"}) if truncated else cut
}

// ---------- activities ----------

Builder :: struct {
	nodes:   [dynamic]core.Activity_Node,
	edges:   [dynamic]core.Activity_Edge,
	counter: int,
	last:    string,
	has_last: bool,
}

new_id :: proc(b: ^Builder, prefix: string) -> string {
	b.counter += 1
	return fmt.aprintf("%s%d", prefix, b.counter)
}

add_node :: proc(b: ^Builder, n: core.Activity_Node) -> string {
	append(&b.nodes, n)
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = n.id})
	b.last, b.has_last = n.id, true
	return n.id
}

action :: proc(b: ^Builder, label: string) -> string {
	return add_node(b, core.Activity_Node{id = new_id(b, "a"), kind = "action", label = label})
}

decision :: proc(b: ^Builder, label: string) -> string {
	return add_node(b, core.Activity_Node{id = new_id(b, "d"), kind = "decision", label = label})
}

build_activity :: proc(tag: core.Tag_Instance, root: Node, src, file: string) -> ^core.Activity {
	if tag.name == "" do return nil
	gran, _ := core.str_map_get(tag.attributes, "granularity")
	if gran != "control-flow" && gran != "statement" && gran != "calls" do gran = "control-flow"
	stmts := statements_in_range(root, tag.start_line, tag.end_line)
	if len(stmts) == 0 do return nil
	b: Builder
	add_node(&b, core.Activity_Node{id = new_id(&b, "init"), kind = "initial"})
	switch gran {
	case "statement":
		for s in stmts do action(&b, short(text(s, src)))
	case "calls":
		for s in stmts {
			for n in core.stack_walk({s}) do if type_of(n) == "invocation_expression" do action(&b, short(text(n, src)))
		}
	case:
		for s in stmts do emit_control_flow(&b, s, src)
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
emit_control_flow :: proc(b: ^Builder, stmt: Node, src: string) {
	switch type_of(stmt) {
	case "if_statement":
		emit_if(b, stmt, src)
	case "for_statement", "foreach_statement", "while_statement", "do_statement":
		emit_loop(b, stmt, src)
	case "return_statement":
		action(b, short(strings.concatenate({"return ", text(stmt, src)})))
	case "throw_statement":
		action(b, short(strings.concatenate({"throw ", text(stmt, src)})))
	case "try_statement":
		action(b, "try")
		for c in core.named_children(stmt) do if type_of(c) == "catch_clause" do action(b, "catch")
	case:
		action(b, short(text(stmt, src)))
	}
}

@(private = "file")
emit_if :: proc(b: ^Builder, stmt: Node, src: string) {
	cond := core.field(stmt, "condition")
	cond_text := "?" if core.node_is_null(cond) else short(text(cond, src))
	d := decision(b, cond_text)
	merge_id := new_id(b, "m")
	consequence := core.field(stmt, "consequence")
	alternative := core.field(stmt, "alternative")
	b.last, b.has_last = d, true
	prev := len(b.edges)
	if !core.node_is_null(consequence) do emit_block_like(b, consequence, src)
	if len(b.edges) > prev do b.edges[prev].guard = "yes"
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = merge_id})
	b.last, b.has_last = d, true
	prev = len(b.edges)
	if !core.node_is_null(alternative) {
		emit_block_like(b, alternative, src)
		if len(b.edges) > prev do b.edges[prev].guard = "no"
		if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = merge_id})
	} else {
		append(&b.edges, core.Activity_Edge{source = d, target = merge_id, guard = "no"})
	}
	append(&b.nodes, core.Activity_Node{id = merge_id, kind = "merge"})
	b.last, b.has_last = merge_id, true
}

@(private = "file")
emit_loop :: proc(b: ^Builder, stmt: Node, src: string) {
	cond := core.field(stmt, "condition")
	label := ""
	if !core.node_is_null(cond) {
		label = short(text(cond, src))
	} else {
		t := text(stmt, src)
		if brace := strings.index_byte(t, '{'); brace >= 0 do t = t[:brace]
		label = short(t)
	}
	d := decision(b, label)
	merge_id := new_id(b, "m")
	body := core.field(stmt, "body")
	b.last, b.has_last = d, true
	prev := len(b.edges)
	if !core.node_is_null(body) do emit_block_like(b, body, src)
	if len(b.edges) > prev do b.edges[prev].guard = "loop"
	if b.has_last do append(&b.edges, core.Activity_Edge{source = b.last, target = d})
	append(&b.edges, core.Activity_Edge{source = d, target = merge_id, guard = "exit"})
	append(&b.nodes, core.Activity_Node{id = merge_id, kind = "merge"})
	b.last, b.has_last = merge_id, true
}

@(private = "file")
emit_block_like :: proc(b: ^Builder, node: Node, src: string) {
	if type_of(node) == "block" {
		for c in core.named_children(node) do if type_of(c) != "comment" do emit_control_flow(b, c, src)
	} else {
		emit_control_flow(b, node, src)
	}
}

// ---------- sequences ----------

Seq_State :: struct {
	root:      string,
	src:       string,
	lifelines: [dynamic]core.Lifeline,
	messages:  [dynamic]core.Message,
	fragments: [dynamic]core.Fragment,
}

ensure_lifeline :: proc(s: ^Seq_State, name: string) {
	for l in s.lifelines do if l.name == name do return
	append(&s.lifelines, core.Lifeline{name = name, represents = name})
}

build_sequence :: proc(tag: core.Tag_Instance, root: Node, src, file: string) -> ^core.Sequence {
	if tag.name == "" do return nil
	root_name, has_root := core.str_map_get(tag.attributes, "root")
	if !has_root do root_name = "this"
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
emit_messages :: proc(stmts: []Node, guards: []string, st: ^Seq_State) {
	guard := strings.join(guards, " and ")
	for stmt in stmts {
		if core.contains_str(BLOCK_HOLDERS, type_of(stmt)) {
			emit_blocks(stmt, guards, st)
			continue
		}
		switch type_of(stmt) {
		case "if_statement":
			emit_seq_if(stmt, guards, st)
		case "while_statement", "do_statement", "for_statement", "foreach_statement":
			emit_seq_loop(stmt, guards, st)
		case "return_statement":
			value: Node
			has_value := false
			for c in core.named_children(stmt) do if type_of(c) != "comment" {value = c;has_value = true;break}
			if has_value do emit_calls_in(value, guard, st, "")
			value_text := strings.trim_space(text(value, st.src)) if has_value else ""
			label := fmt.aprintf("return %s", value_text) if value_text != "" else "return"
			append(&st.messages, core.Message{sender = st.root, receiver = st.root, label = label, is_return = true, guard = guard})
		case "local_declaration_statement":
			decl, ok := core.named_child_of_type(stmt, "variable_declaration")
			if !ok do continue
			for d in core.named_children(decl) {
				if type_of(d) != "variable_declarator" do continue
				name_node := core.field(d, "name")
				name := strings.trim_space(text(name_node, st.src))
				init: Node
				has_init := false
				for c in core.named_children(d) {
					if !core.node_is_null(name_node) && core.same_node(c, name_node) do continue
					init, has_init = c, true
				}
				if has_init do emit_calls_in(init, guard, st, name)
			}
		case "expression_statement":
			inner := core.named_child(stmt, 0) if core.named_child_count(stmt) > 0 else Node{}
			if core.named_child_count(stmt) > 0 && type_of(inner) == "assignment_expression" {
				left := core.field(inner, "left")
				right := core.field(inner, "right")
				target := strings.trim_space(text(left, st.src))
				if !core.node_is_null(right) do emit_calls_in(right, guard, st, target)
			} else {
				emit_calls_in(stmt, guard, st, "")
			}
		case:
			emit_calls_in(stmt, guard, st, "")
		}
	}
}

@(private = "file")
branch_stmts :: proc(n: Node) -> [dynamic]Node {
	out: [dynamic]Node
	if type_of(n) == "block" {
		for c in core.named_children(n) do if type_of(c) != "comment" do append(&out, c)
	} else {
		append(&out, n)
	}
	return out
}

// Nodes that hold statements and have no fragment of their own.
@(private = "file")
BLOCK_HOLDERS :: []string{"block", "using_statement", "lock_statement", "try_statement", "catch_clause", "finally_clause", "switch_statement", "switch_body", "switch_section", "checked_statement", "unsafe_statement", "fixed_statement", "labeled_statement"}

@(private = "file")
emit_blocks :: proc(node: Node, guards: []string, st: ^Seq_State) {
	for c in core.named_children(node) {
		if core.contains_str(BLOCK_HOLDERS, type_of(c)) || strings.has_suffix(type_of(c), "_statement") {
			emit_messages({c}, guards, st)
		} else {
			emit_calls_in(c, strings.join(guards, " and "), st, "")
		}
	}
}

@(private = "file")
emit_seq_loop :: proc(stmt: Node, guards: []string, st: ^Seq_State) {
	calls :: proc(stmt: Node, field: string, guards: []string, st: ^Seq_State) {
		for c, i in core.children(stmt) do if core.child_field_name(stmt, i) == field do emit_calls_in(c, strings.join(guards, " and "), st, "")
	}
	body := core.field(stmt, "body")
	is_do := type_of(stmt) == "do_statement"
	calls(stmt, "initializer", guards, st) // `for`
	calls(stmt, "right", guards, st) // `foreach`
	start := len(st.messages)
	if !is_do do calls(stmt, "condition", guards, st)
	if !core.node_is_null(body) do emit_messages(branch_stmts(body)[:], guards, st)
	if is_do do calls(stmt, "condition", guards, st)
	calls(stmt, "update", guards, st)
	last := len(st.messages) - 1
	if last < start do return
	label := ""
	if is_do {
		label = fmt.aprintf("do while (%s)", strings.trim_space(text(core.field(stmt, "condition"), st.src)))
	} else {
		label = text(stmt, st.src)
		if !core.node_is_null(body) do label = label[:core.start_byte(body) - core.start_byte(stmt)]
		label = strings.join(strings.fields(label), " ")
	}
	append(&st.fragments, core.Fragment{kind = "loop", label = label, start_row = start, end_row = last})
}

@(private = "file")
emit_seq_if :: proc(stmt: Node, guards: []string, st: ^Seq_State) {
	cond := core.field(stmt, "condition")
	cond_text := strings.trim_space(text(cond, st.src))
	if !core.node_is_null(cond) do emit_calls_in(cond, strings.join(guards, " and "), st, "")
	consequence := core.field(stmt, "consequence")
	alternative := core.field(stmt, "alternative")
	has_else := !core.node_is_null(alternative)
	with :: proc(guards: []string, g: string) -> []string {
		if g == "" do return guards
		out: [dynamic]string
		for x in guards do append(&out, x)
		append(&out, g)
		return out[:]
	}
	if !core.node_is_null(consequence) {
		body_start := len(st.messages)
		emit_messages(branch_stmts(consequence)[:], with(guards, cond_text), st)
		body_end := len(st.messages) - 1
		if body_end >= body_start do append(&st.fragments, core.Fragment{kind = "alt" if has_else else "opt", label = cond_text, start_row = body_start, end_row = body_end})
	}
	if has_else {
		neg := fmt.aprintf("!(%s)", cond_text) if cond_text != "" else ""
		else_start := len(st.messages)
		emit_messages(branch_stmts(alternative)[:], with(guards, neg), st)
		else_end := len(st.messages) - 1
		if else_end >= else_start do append(&st.fragments, core.Fragment{kind = "alt", label = fmt.aprintf("else (%s is false)", cond_text), start_row = else_start, end_row = else_end})
	}
}

@(private = "file")
emit_calls_in :: proc(n: Node, guard: string, st: ^Seq_State, return_label: string) {
	invs: [dynamic]Node
	post_order(n, &invs)
	for inv, i in invs {
		rl := return_label if i == len(invs) - 1 else ""
		sender, receiver, label := resolve_invocation(inv, st.src, st.root)
		ensure_lifeline(st, receiver)
		ensure_lifeline(st, sender)
		append(&st.messages, core.Message{sender = sender, receiver = receiver, label = label, guard = guard})
		append(&st.messages, core.Message{sender = receiver, receiver = sender, label = rl, is_return = true, guard = guard})
	}
}

@(private = "file")
post_order :: proc(n: Node, out: ^[dynamic]Node) {
	for c in core.children(n) do post_order(c, out)
	if type_of(n) == "invocation_expression" do append(out, n)
}

@(private = "file")
resolve_invocation :: proc(inv: Node, src, root: string) -> (string, string, string) {
	fn := core.field(inv, "function")
	if core.node_is_null(fn) do return root, "module", "()"
	if type_of(fn) == "member_access_expression" {
		expr := core.field(fn, "expression")
		name := core.field(fn, "name")
		receiver := "obj" if core.node_is_null(expr) else text(expr, src)
		label := strings.concatenate({"method" if core.node_is_null(name) else text(name, src), "()"})
		return root, receiver, label
	}
	return root, "module", strings.concatenate({text(fn, src), "()"})
}
