// The front end of the abstraction engine (`abstraction/frontend.py`): index the
// units, normalize the token streams, and find the outputs of one function. The
// order of every walk follows the Python port, because the reports are compared
// byte for byte (tests/run_diff.py).
package abstraction

import "core:fmt"
import "core:slice"
import "core:strings"
import "core:unicode/utf8"
import "cdec:core"

Output :: struct {
	kind:       string,
	conditions: [dynamic]string,
	tokens:     [dynamic]string,
	guard:      bool,
	text:       string,
	lineno:     int,
}

Unit :: struct {
	qualname:     string,
	path:         string,
	lineno:       int,
	kind:         string,
	returns:      string,
	params:       [dynamic]string,
	tokens:       [dynamic]string,
	node:         Node,
	spec:         Spec,
	doc:          ^Doc,
	ctx:          ^Context,
	outputs:      [dynamic]Output,
	have_outputs: bool,
}

Context :: struct {
	declaring: map[Key]bool,
	defnames:  map[Key]bool,
	members:   map[Key]bool,
	skipped:   map[Key]bool,
}

Cond :: struct {
	kind:     string, // test | foreach | case | catch
	node:     Node,
	parts:    [dynamic]Node,
	polarity: bool,
	labels:   [dynamic]Node,
}

Atom :: struct {
	prefix: string,
	parts:  [dynamic]Node,
	ident:  Key,
}

Def :: struct {
	order:      int,
	atom:       Atom,
	conditions: [dynamic]Cond,
	uses:       map[string]bool,
}

Site :: struct {
	kind:      string,
	value:     Node,
	has_value: bool,
	conds:     [dynamic]Cond,
	stmt:      Node,
	has_stmt:  bool,
	text:      string,
}

same_cond :: proc(a, b: Cond) -> bool {
	return a.kind == b.kind && key_of(a.node) == key_of(b.node) && a.polarity == b.polarity
}

flipped :: proc(c: Cond) -> Cond {
	return Cond{c.kind, c.node, c.parts, !c.polarity, c.labels}
}

with_cond :: proc(conds: []Cond, c: Cond) -> [dynamic]Cond {
	out: [dynamic]Cond
	for x in conds do append(&out, x)
	append(&out, c)
	return out
}

copy_conds :: proc(conds: []Cond) -> [dynamic]Cond {
	out: [dynamic]Cond
	for x in conds do append(&out, x)
	return out
}

one :: proc(n: Node) -> [dynamic]Node {
	out: [dynamic]Node
	append(&out, n)
	return out
}

// ---------- the files of a source tree ----------

Source :: struct {
	abs, rel, mod: string,
}

source_files :: proc(root: string, p: ^Profile) -> [dynamic]Source {
	out: [dynamic]Source
	for f in core.walk_source_files(root, p.grammar_suffixes[:], p.skip_dirs[:], p.skip_names[:]) {
		name := strings.to_lower(f.rel) when ODIN_OS == .Windows else f.rel
		skipped := false
		for s in p.skip_suffixes do if strings.has_suffix(name, s) do skipped = true
		if !skipped do append(&out, Source{f.abs, f.rel, f.mod})
	}
	return out
}

grammar_of :: proc(p: ^Profile, rel: string) -> string {
	name := strings.to_lower(rel) when ODIN_OS == .Windows else rel
	for s, i in p.grammar_suffixes do if strings.has_suffix(name, s) do return p.grammar_names[i]
	return ""
}

// The `<script>` bodies of a Svelte file. Every other byte becomes a space, and the
// newlines stay, so that a node keeps the line and the byte offset of the file.
script_only :: proc(data: string) -> string {
	out := make([]byte, len(data))
	for i in 0 ..< len(data) do out[i] = data[i] if data[i] == '\n' || data[i] == '\r' else ' '
	lower := strings.to_lower(data)
	at := 0
	for {
		rel_start := strings.index(lower[at:], "<script")
		if rel_start < 0 do break
		after := at + rel_start + len("<script")
		if after < len(lower) {
			c := lower[after]
			if (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_' || c == '-' || c >= 0x80 {
				at = after
				continue
			}
		}
		gt := strings.index_byte(lower[after:], '>')
		if gt < 0 do break
		body := after + gt
		end_rel := strings.index(lower[body + 1:], "</script")
		if end_rel < 0 do break
		end := body + 1 + end_rel
		copy(out[body + 1:end], data[body + 1:end])
		at = end + len("</script")
	}
	return string(out)
}

parse_doc :: proc(p: ^Profile, data, rel, mod: string) -> ^Doc {
	grammar := grammar_of(p, rel)
	src := script_only(data) if grammar == "svelte" else data
	parsed := core.parse_with(grammar_language(grammar), src)
	d := new(Doc)
	d^ = Doc{p = p, src = parsed.source, root = parsed.root, rel = rel, mod = mod}
	return d
}

// ---------- small helpers ----------

one_line :: proc(d: ^Doc, nodes: []Node) -> string {
	parts: [dynamic]string
	for n in nodes do append(&parts, core.collapse_ws(text(d, n)))
	return strings.join(parts[:], " ")
}

@(private = "file")
no_space :: proc(s: string) -> string {
	b := strings.builder_make()
	for r in s do if !strings.is_space(r) do strings.write_rune(&b, r)
	return strings.to_string(b)
}

operator_of :: proc(d: ^Doc, node: Node) -> string {
	for name in ([]string{"operator", "operators"}) {
		c := core.field(node, name)
		if !core.node_is_null(c) do return core.collapse_ws(text(d, c))
	}
	kids := children_of(node)
	for c in kids do if ntype(c) == "operator" do return text(d, c)
	for c in kids do if !core.is_named(c) && !d.p.punctuation[ntype(c)] do return ntype(c)
	return ""
}

// The name at the root of `a.b[c].d()`, or "" (also for `this`).
root_of :: proc(d: ^Doc, start: Node) -> (string, bool) {
	node := start
	for !core.node_is_null(node) {
		t := ntype(node)
		_, is_root := d.p.roots[t]
		if !is_root && !d.p.parens[t] do break
		sel: core.Value = d.p.roots[t] if is_root else core.Value("#0")
		inner, ok := first(d, node, sel)
		if !ok do break
		node = inner
	}
	if !core.node_is_null(node) && d.p.identifiers[ntype(node)] do return text(d, node), true
	return "", false
}

callee_of :: proc(d: ^Doc, node: Node) -> (string, bool) {
	t := ntype(node)
	sel, is_root := d.p.roots[t]
	if !is_root do sel = "#0"
	inner, ok := first(d, node, sel)
	if ok && d.p.identifiers[ntype(inner)] do return text(d, inner), true
	return "", false
}

erased_keys :: proc(d: ^Doc, node: Node) -> map[Key]bool {
	out: map[Key]bool
	sels, ok := d.p.erase[ntype(node)]
	if !ok do return out
	for sel in sels do for n in select(d, node, sel) do out[key_of(n)] = true
	return out
}

// The identifiers that an assignment target, a pattern or a loop header binds.
targets :: proc(d: ^Doc, nodes: []Node) -> [dynamic]Node {
	out: [dynamic]Node
	for node in nodes {
		t := ntype(node)
		_, is_root := d.p.roots[t]
		if d.p.identifiers[t] {
			append(&out, node)
		} else if sel, unwrap := d.p.target_unwrap[t]; unwrap {
			inner := select(d, node, sel)
			for n in targets(d, inner[:]) do append(&out, n)
		} else if is_root || d.p.literals[t] || d.p.skip[t] {
			continue
		} else {
			erased := erased_keys(d, node)
			kept: [dynamic]Node
			for c in named_of(node) do if !(key_of(c) in erased) do append(&kept, c)
			for n in targets(d, kept[:]) do append(&out, n)
		}
	}
	return out
}

names_of :: proc(d: ^Doc, nodes: []Node) -> [dynamic]string {
	out: [dynamic]string
	for n in targets(d, nodes) do append(&out, text(d, n))
	return out
}

own_nodes :: proc(d: ^Doc, fn: Node, spec: Spec) -> [dynamic]Node {
	out: [dynamic]Node
	stack := select(d, fn, spec_value(spec, "params"))
	for n in select(d, fn, spec_value(spec, "body")) do append(&stack, n)
	for len(stack) > 0 {
		node := pop(&stack)
		append(&out, node)
		if !d.p.nested[ntype(node)] do for c in children_of(node) do append(&stack, c)
	}
	return out
}

Param :: struct {
	names:     [dynamic]Node,
	type_node: Node,
	has_type:  bool,
	spec:      Spec,
	modifiers: [dynamic]string,
}

params_of :: proc(d: ^Doc, fn: Node, spec: Spec) -> [dynamic]Param {
	out: [dynamic]Param
	for holder in select(d, fn, spec_value(spec, "params")) {
		for child in named_of(holder) {
			pspec, ok := d.p.params[ntype(child)]
			if !ok do continue
			named := select(d, child, spec_value(pspec, "name"))
			prm := Param{names = targets(d, named[:]), spec = pspec}
			prm.type_node, prm.has_type = first(d, child, spec_value(pspec, "type"))
			for m in select(d, child, spec_value(pspec, "modifiers")) do append(&prm.modifiers, text(d, m))
			append(&out, prm)
		}
	}
	return out
}

type_text :: proc(d: ^Doc, node: Node, has: bool) -> string {
	if !has do return "?"
	t := strings.trim_left(no_space(text(d, node)), ":")
	if len(t) > 1 && t[0] == t[len(t) - 1] && (t[0] == '"' || t[0] == '\'') do t = t[1:len(t) - 1]
	for prefix in d.p.type_drop do t, _ = strings.replace_all(t, prefix, "")
	return t if t != "" else "?"
}

name_node :: proc(d: ^Doc, node: Node, spec: Spec) -> (Node, bool) {
	if n, ok := first(d, node, spec_value(spec, "name")); ok do return n, true
	parent := core.node_parent(node)
	if core.node_is_null(parent) do return {}, false
	sel, has := d.p.name_from_parent[ntype(parent)]
	if !has do return {}, false
	return first(d, parent, sel)
}

name_text :: proc(d: ^Doc, n: Node, has := true) -> string {
	if !has do return ""
	out, _ := strings.replace_all(no_space(text(d, n)), ":", ".")
	return out
}

// ---------- indexing ----------

index_doc :: proc(d: ^Doc) -> [dynamic]Unit {
	out: [dynamic]Unit
	module := d.mod
	if dot := strings.last_index_byte(module, '.'); dot >= 0 do module = module[:dot]
	module, _ = strings.replace_all(module, "/", ".")
	if strings.has_suffix(module, "__init__") do module = strings.trim_right(module[:len(module) - len("__init__")], ".")
	prefix := strings.concatenate({module, "."}) if d.p.module_prefix && module != "" else ""
	walk_units(d, d.root, prefix, false, false, &out)
	return out
}

@(private = "file")
walk_units :: proc(d: ^Doc, node: Node, start_prefix: string, in_class, start_ns: bool, out: ^[dynamic]Unit) {
	prefix, in_ns := start_prefix, start_ns
	for child in named_of(node) {
		fspec := function_spec(d, child)
		cspec: Spec
		nspec: Spec
		if fspec == nil do cspec = d.p.classes[ntype(child)]
		if fspec == nil && cspec == nil do nspec = d.p.namespaces[ntype(child)]
		if fspec != nil {
			nm, has := name_node(d, child, fspec)
			if !has {
				walk_units(d, child, prefix, in_class, in_ns, out)
				continue
			}
			name := name_text(d, nm)
			method := in_class || d.p.method_names[ntype(nm)]
			if !core.ts_has_error(child) do append(out, function_unit(d, child, fspec, strings.concatenate({prefix, name}), "method" if method else "function", in_class))
			walk_units(d, child, strings.concatenate({prefix, name, ".<locals>."}), false, in_ns, out)
		} else if cspec != nil {
			nm, has := first(d, child, spec_value(cspec, "name"))
			name := name_text(d, nm, has)
			if !core.ts_has_error(child) do append(out, class_unit(d, child, cspec, strings.concatenate({prefix, name})))
			walk_units(d, child, strings.concatenate({prefix, name, "."}), true, in_ns, out)
		} else if nspec != nil {
			nm, has := first(d, child, spec_value(nspec, "name"))
			inner := strings.concatenate({prefix if in_ns else "", name_text(d, nm, has), "."})
			if core.get_bool(nspec, "file") {
				prefix, in_ns = inner, true // The namespace holds the declarations that follow it.
			} else {
				walk_units(d, child, inner, false, true, out)
			}
		} else {
			walk_units(d, child, prefix, in_class, in_ns, out)
		}
	}
}

@(private = "file")
function_unit :: proc(d: ^Doc, node: Node, spec: Spec, qualname, kind: string, in_class: bool) -> Unit {
	key_types: [dynamic]string
	for prm, i in params_of(d, node, spec) {
		if i == 0 && in_class && len(prm.names) > 0 && d.p.self_names[text(d, prm.names[0])] do continue
		if kv, has := core.map_get(prm.spec, "key"); has {
			if b, is_bool := kv.(bool); is_bool && !b do continue
		}
		kept: [dynamic]string
		for m in prm.modifiers do if d.p.key_modifiers[m] do append(&kept, m)
		append(&kept, type_text(d, prm.type_node, prm.has_type))
		joined := strings.join(kept[:], " ")
		for _ in 0 ..< max(len(prm.names), 1) do append(&key_types, joined)
	}
	slice.sort(key_types[:])
	returns := "void"
	if !core.get_bool(spec, "void") {
		r, has := first(d, node, spec_value(spec, "returns"))
		returns = type_text(d, r, has)
	}
	ctx := context_of(d, node)
	return Unit{qualname = qualname, path = d.rel, lineno = core.start_line(node), kind = kind, returns = returns, params = key_types, tokens = normalize(d, ctx, node), node = node, spec = spec, doc = d, ctx = ctx}
}

@(private = "file")
class_unit :: proc(d: ^Doc, node: Node, spec: Spec, qualname: string) -> Unit {
	names: [dynamic]string
	for body in select(d, node, spec_value(spec, "body")) {
		for child in named_of(body) {
			sel, ok := d.p.members[ntype(child)]
			if !ok do continue
			for n in select(d, child, sel) do append(&names, name_text(d, n))
		}
	}
	slice.sort(names[:])
	ctx := context_of(d, node)
	return Unit{qualname = qualname, path = d.rel, lineno = core.start_line(node), kind = "class", returns = "class", params = names, tokens = normalize(d, ctx, node), node = node, spec = spec, doc = d, ctx = ctx}
}

// The declaring identifiers, definition names, member names and docstrings of a subtree.
context_of :: proc(d: ^Doc, top: Node) -> ^Context {
	ctx := new(Context)
	stack: [dynamic]Node
	append(&stack, top)
	for len(stack) > 0 {
		node := pop(&stack)
		for c in children_of(node) do append(&stack, c)
		t := ntype(node)
		fspec := function_spec(d, node)
		cspec := d.p.classes[t]
		if fspec != nil || cspec != nil {
			spec := fspec if fspec != nil else cspec
			if nm, ok := first(d, node, spec_value(spec, "name")); ok do ctx.defnames[key_of(nm)] = true
			if d.p.docstrings {
				for body in select(d, node, spec_value(spec, "body")) {
					stmts: [dynamic]Node
					for c in named_of(body) do if !d.p.skip[ntype(c)] do append(&stmts, c)
					if len(stmts) > 0 && ntype(stmts[0]) == "expression_statement" {
						inner := named_of(stmts[0])
						if len(inner) == 1 && ntype(inner[0]) == "string" do ctx.skipped[key_of(stmts[0])] = true
					}
				}
			}
			if fspec != nil do for prm in params_of(d, node, fspec) do for n in prm.names do ctx.declaring[key_of(n)] = true
		}
		if sel, ok := d.p.member_names[t]; ok do for n in select(d, node, sel) do ctx.members[key_of(n)] = true
		if sel, ok := d.p.binders[t]; ok {
			picked := select(d, node, sel)
			for n in targets(d, picked[:]) do ctx.declaring[key_of(n)] = true
		}
		for n in bound(d, node) do ctx.declaring[key_of(n)] = true
	}
	return ctx
}

// The identifiers that a statement binds as locals.
@(private = "file")
bound :: proc(d: ^Doc, node: Node) -> [dynamic]Node {
	out: [dynamic]Node
	add :: proc(out: ^[dynamic]Node, nodes: [dynamic]Node) {for n in nodes do append(out, n)}
	role := role_of(d, node)
	if role != nil {
		r := core.get_str(role, "role")
		augmented := core.get_bool(role, "augmented")
		switch {
		case r == "declare":
			for decl in select(d, node, spec_value(role, "declarators")) {
				picked := select(d, decl, spec_value(role, "name"))
				add(&out, targets(d, picked[:]))
			}
		case r == "assign" && !augmented:
			op := operator_of(d, node) if core.get_bool(role, "op") else "="
			if op == ":=" || (d.p.assign_declares && op == "=") {
				picked := select(d, node, spec_value(role, "left"))
				add(&out, targets(d, picked[:]))
			}
		case r == "assign" && d.p.assign_declares:
			for n in select(d, node, spec_value(role, "left")) do if d.p.identifiers[ntype(n)] do append(&out, n)
		case r == "foreach":
			picked := select(d, node, spec_value(role, "left"))
			add(&out, targets(d, picked[:]))
		case r == "loop":
			picked := select(d, node, spec_value(role, "binds"))
			add(&out, targets(d, picked[:]))
		}
	}
	if c, ok := d.p.catches[ntype(node)]; ok {
		picked := select(d, node, spec_value(c, "name"))
		add(&out, targets(d, picked[:]))
	}
	if a, ok := d.p.aliases[ntype(node)]; ok {
		picked := select(d, node, spec_value(a, "alias"))
		add(&out, targets(d, picked[:]))
	}
	return out
}

// ---------- the normalizer ----------

Normalizer :: struct {
	d:       ^Doc,
	ctx:     ^Context,
	aliases: map[string]string,
}

alias :: proc(n: ^Normalizer, name: string) -> string {
	if a, ok := n.aliases[name]; ok do return a
	a := fmt.aprintf("v%d", len(n.aliases))
	n.aliases[name] = a
	return a
}

normalize :: proc(d: ^Doc, ctx: ^Context, node: Node) -> [dynamic]string {
	n := Normalizer{d = d, ctx = ctx}
	return norm_tokens(&n, node)
}

norm_tokens :: proc(n: ^Normalizer, node: Node) -> [dynamic]string {
	out: [dynamic]string
	visit(n, node, &out)
	return out
}

@(private = "file")
visit :: proc(n: ^Normalizer, node: Node, out: ^[dynamic]string) {
	d := n.d
	t := ntype(node)
	k := key_of(node)
	if d.p.skip[t] || k in n.ctx.skipped do return
	if k in n.ctx.defnames {
		append(out, "_")
		return
	}
	if d.p.prebind[t] {
		// The element comes before the `for` clause: bind the targets first.
		stack: [dynamic]Node
		append(&stack, node)
		for len(stack) > 0 {
			current := pop(&stack)
			if d.p.identifiers[ntype(current)] && key_of(current) in n.ctx.declaring do alias(n, text(d, current))
			kids := children_of(current)
			#reverse for c in kids do append(&stack, c)
		}
	}
	if d.p.identifiers[t] {
		name := text(d, node)
		if k in n.ctx.members {
			append(out, name)
		} else if k in n.ctx.declaring || name in n.aliases {
			append(out, alias(n, name))
		} else {
			append(out, name)
		}
		return
	}
	if d.p.literals[t] {
		append(out, t)
		return
	}
	if !core.is_named(node) {
		if !d.p.punctuation[t] do append(out, t)
		return
	}
	append(out, t)
	erased := erased_keys(d, node)
	for c in children_of(node) do if !(key_of(c) in erased) do visit(n, c, out)
	if core.child_count(node) == 0 do append(out, text(d, node))
}

// ---------- the collector ----------

Collector :: struct {
	d:           ^Doc,
	ctx:         ^Context,
	fresh:       map[string]bool,
	declared:    map[string]bool,
	shared:      map[string]bool,
	defs:        map[string][dynamic]^Def,
	sites:       [dynamic]Site,
	counter:     int,
	tail_return: bool,
}

collect :: proc(u: ^Unit) -> ^Collector {
	d := u.doc
	c := new(Collector)
	c.d, c.ctx = d, u.ctx
	c.fresh, c.declared, c.shared = scope_of(u)
	fn, spec := u.node, u.spec
	body := select(d, fn, spec_value(spec, "body"))
	void := u.returns == "void"
	value: Node
	has_value := false
	if len(body) == 1 {
		if sel, ok := d.p.expr_bodies[ntype(body[0])]; ok {
			value, has_value = first(d, body[0], sel)
		} else if core.get_bool(spec, "expression_body") && role_name(d, body[0]) != "block" {
			value, has_value = body[0], true
		}
	}
	end: [dynamic]Cond
	ends: bool
	if has_value {
		// An expression body returns its value, unless the function is void.
		if void {
			expression(c, value, value, nil, false)
		} else {
			append(&c.sites, Site{kind = "return", value = value, has_value = true, stmt = value, has_stmt = true})
		}
		ends = !void
	} else {
		stmts := statements_of(c, body[:])
		end = walk(c, stmts[:], nil, d.p.implicit_return)
		ends = terminates(c, stmts[:]) || c.tail_return
	}
	if !ends do append(&c.sites, Site{kind = "return", conds = end})
	return c
}

@(private = "file")
filtered :: proc(d: ^Doc, nodes: []Node) -> [dynamic]Node {
	out: [dynamic]Node
	for n in nodes do if !d.p.not_statements[ntype(n)] do append(&out, n)
	return out
}

block_statements :: proc(c: ^Collector, block: Node) -> [dynamic]Node {
	spec := role_of(c.d, block)
	sel: core.Value = "*"
	if spec != nil && core.map_has(spec, "body") do sel = spec_value(spec, "body")
	picked := select(c.d, block, sel)
	return filtered(c.d, picked[:])
}

statements_of :: proc(c: ^Collector, nodes: []Node) -> [dynamic]Node {
	if len(nodes) == 1 && role_name(c.d, nodes[0]) == "block" do return block_statements(c, nodes[0])
	return filtered(c.d, nodes)
}

is_raise_call :: proc(c: ^Collector, node: Node) -> bool {
	if !c.d.p.calls[ntype(node)] do return false
	name, ok := callee_of(c.d, node)
	return ok && c.d.p.raise_calls[name]
}

Branch :: struct {
	test:     Node,
	has_test: bool,
	body:     [dynamic]Node,
}

if_chain :: proc(c: ^Collector, stmt: Node, role: Spec) -> (chain: [dynamic]Branch, other: [dynamic]Node, has_other: bool) {
	d := c.d
	b := Branch{}
	b.test, b.has_test = first(d, stmt, spec_value(role, "condition"))
	picked := select(d, stmt, spec_value(role, "body"))
	b.body = statements_of(c, picked[:])
	append(&chain, b)
	for alt in select(d, stmt, spec_value(role, "alternatives")) {
		t := ntype(alt)
		if e, ok := d.p.elifs[t]; ok {
			x := Branch{}
			x.test, x.has_test = first(d, alt, spec_value(e, "condition"))
			inner := select(d, alt, spec_value(e, "body"))
			x.body = statements_of(c, inner[:])
			append(&chain, x)
		} else if sel, is_else := d.p.elses[t]; is_else {
			inner := select(d, alt, sel)
			other, has_other = statements_of(c, inner[:]), true
		} else {
			single := one(alt)
			other, has_other = statements_of(c, single[:]), true
		}
	}
	return
}

// True when each path through `body` ends in a return or a raise.
terminates :: proc(c: ^Collector, body: []Node) -> bool {
	if len(body) == 0 do return false
	last := body[len(body) - 1]
	role := role_of(c.d, last)
	r := core.get_str(role, "role")
	switch r {
	case "block":
		stmts := block_statements(c, last)
		return terminates(c, stmts[:])
	case "if":
		chain, other, has_other := if_chain(c, last, role)
		if !has_other do return false
		for b in chain do if !terminates(c, b.body[:]) do return false
		return terminates(c, other[:])
	case "expr":
		inner, ok := first(c.d, last, "#0")
		return ok && is_raise_call(c, inner)
	}
	return r == "return" || r == "raise" || is_raise_call(c, last)
}

define :: proc(c: ^Collector, names: []string, atom: Atom, conds: []Cond) {
	item := new(Def)
	item.order = c.counter
	c.counter += 1
	item.atom = atom
	item.conditions = copy_conds(conds)
	item.uses = names_read(c, atom.parts[:])
	for name in names {
		list := c.defs[name]
		append(&list, item)
		c.defs[name] = list
	}
}

atom_of :: proc(prefix: string, parts: [dynamic]Node, ident: Key) -> Atom {
	return Atom{prefix, parts, ident}
}

// The names that the nodes read, without member names.
names_read :: proc(c: ^Collector, nodes: []Node) -> map[string]bool {
	found: map[string]bool
	stack: [dynamic]Node
	for n in nodes do append(&stack, n)
	for len(stack) > 0 {
		node := pop(&stack)
		if c.d.p.identifiers[ntype(node)] {
			if !(key_of(node) in c.ctx.members) do found[text(c.d, node)] = true
			continue
		}
		for ch in children_of(node) do append(&stack, ch)
	}
	return found
}

effect :: proc(c: ^Collector, value, stmt: Node, conds: []Cond, msg := "") {
	append(&c.sites, Site{kind = "effect", value = value, has_value = true, conds = copy_conds(conds), stmt = stmt, has_stmt = true, text = msg})
}

site :: proc(c: ^Collector, kind: string, value: Node, has_value: bool, conds: []Cond, stmt: Node) {
	append(&c.sites, Site{kind = kind, value = value, has_value = has_value, conds = copy_conds(conds), stmt = stmt, has_stmt = true})
}

mutate :: proc(c: ^Collector, root: string, has_root: bool, stmt: Node, conds: []Cond) {
	if has_root && c.fresh[root] {
		define(c, {root}, atom_of("", one(stmt), key_of(stmt)), conds)
	} else {
		effect(c, stmt, stmt, conds)
	}
}

write :: proc(c: ^Collector, target, stmt: Node, conds: []Cond) {
	d := c.d
	t := ntype(target)
	_, is_root := d.p.roots[t]
	if d.p.identifiers[t] {
		name := text(d, target)
		if !c.shared[name] && (d.p.assign_declares || c.declared[name]) {
			define(c, {name}, atom_of("", one(stmt), key_of(stmt)), conds)
		} else {
			effect(c, stmt, stmt, conds) // A field, a property, a global.
		}
	} else if sel, unwrap := d.p.target_unwrap[t]; unwrap {
		for inner in select(d, target, sel) do write(c, inner, stmt, conds)
	} else if is_root || d.p.parens[t] {
		root, ok := root_of(d, target)
		mutate(c, root, ok, stmt, conds)
	} else if !d.p.literals[t] {
		for child in named_of(target) do if !d.p.skip[ntype(child)] do write(c, child, stmt, conds)
	}
}

// An expression in the place of a statement.
expression :: proc(c: ^Collector, expr, stmt: Node, conds: []Cond, last: bool) {
	d := c.d
	role := role_of(d, expr)
	r := core.get_str(role, "role")
	switch {
	case r == "yield":
		v, has := first(d, expr, spec_value(role, "value"))
		site(c, "yield", v, has, conds, stmt)
	case r == "assign":
		if len(select(d, expr, spec_value(role, "right"))) == 0 do return // An annotation without a value.
		for target in select(d, expr, spec_value(role, "left")) do write(c, target, stmt, conds)
	case r == "update" && (!core.map_has(role, "ops") || core.contains_str(core.get_str_list(role, "ops")[:], operator_of(d, expr))):
		for target in select(d, expr, spec_value(role, "target")) do write(c, target, stmt, conds)
	case r == "call":
		if is_raise_call(c, expr) {
			site(c, "raise", expr, true, conds, stmt)
			return
		}
		if last {
			site(c, "return", expr, true, conds, stmt)
			c.tail_return = true
		}
		root, ok := root_of(d, expr)
		mutate(c, root, ok, stmt, conds)
	case last && role == nil:
		site(c, "return", expr, true, conds, stmt)
		c.tail_return = true
	}
}

declare :: proc(c: ^Collector, node: Node, role: Spec, stmt: Node, conds: []Cond, start_resource: bool, msg := "") {
	d := c.d
	resource := start_resource || len(select(d, node, spec_value(role, "resource"))) > 0
	for decl in select(d, node, spec_value(role, "declarators")) {
		value, has := first(d, decl, spec_value(role, "value"))
		if resource && has && d.p.calls[ntype(value)] {
			root, ok := root_of(d, value)
			if !(ok && c.fresh[root]) do effect(c, decl, stmt, conds, msg) // Acquiring a resource runs code.
		}
		picked := select(d, decl, spec_value(role, "name"))
		names := names_of(d, picked[:])
		define(c, names[:], atom_of("", one(decl), key_of(decl)), conds)
	}
}

// Walk `body` under `conds`. Return the conditions at the end of the body.
walk :: proc(c: ^Collector, body: []Node, start: []Cond, tail := false) -> [dynamic]Cond {
	d := c.d
	conds := copy_conds(start)
	for stmt, index in body {
		last := tail && index == len(body) - 1
		fspec := function_spec(d, stmt)
		cspec := d.p.classes[ntype(stmt)]
		if fspec != nil || cspec != nil {
			spec := fspec if fspec != nil else cspec
			if nm, ok := first(d, stmt, spec_value(spec, "name")); ok do define(c, {name_text(d, nm)}, atom_of("", one(stmt), key_of(stmt)), conds[:])
			continue
		}
		role := role_of(d, stmt)
		r := core.get_str(role, "role")
		switch {
		case role == nil || r == "":
			// A statement without a role: walk the blocks that it holds.
			for child in named_of(stmt) {
				if role_name(d, child) == "block" {
					stmts := block_statements(c, child)
					conds = walk(c, stmts[:], conds[:])
				}
			}
			if last && d.p.implicit_return && !d.p.not_statements[ntype(stmt)] do expression(c, stmt, stmt, conds[:], true)
		case r == "block":
			stmts := block_statements(c, stmt)
			conds = walk(c, stmts[:], conds[:], last)
		case r == "return" || r == "raise":
			v, has := first(d, stmt, spec_value(role, "value"))
			site(c, r, v, has, conds[:], stmt)
		case r == "if":
			chain, other, _ := if_chain(c, stmt, role)
			conds = walk_if(c, chain[:], other[:], conds[:])
		case r == "foreach":
			left := select(d, stmt, spec_value(role, "left"))
			parts: [dynamic]Node
			for n in left do append(&parts, n)
			for n in select(d, stmt, spec_value(role, "right")) do append(&parts, n)
			names := names_of(d, left[:])
			define(c, names[:], atom_of(ntype(stmt), parts, key_of(stmt)), conds[:])
			inner := select(d, stmt, spec_value(role, "body"))
			stmts := statements_of(c, inner[:])
			walk(c, stmts[:], with_cond(conds[:], Cond{kind = "foreach", node = stmt, parts = parts, polarity = true})[:])
			orelse := select(d, stmt, spec_value(role, "orelse"))
			else_stmts := statements_of(c, orelse[:])
			walk(c, else_stmts[:], conds[:])
		case r == "loop":
			for init in select(d, stmt, spec_value(role, "init")) {
				single := one(init)
				walk(c, single[:], conds[:])
			}
			binds := select(d, stmt, spec_value(role, "binds"))
			if len(binds) > 0 {
				names := names_of(d, binds[:])
				define(c, names[:], atom_of("", binds, key_of(binds[0])), conds[:])
			}
			looping := copy_conds(conds[:])
			if test, ok := first(d, stmt, spec_value(role, "condition")); ok do looping = with_cond(conds[:], Cond{kind = "test", node = test, parts = one(test), polarity = true})
			inner := select(d, stmt, spec_value(role, "body"))
			stmts := statements_of(c, inner[:])
			walk(c, stmts[:], looping[:])
			for update in select(d, stmt, spec_value(role, "update")) do expression(c, update, update, looping[:], false)
			orelse := select(d, stmt, spec_value(role, "orelse"))
			else_stmts := statements_of(c, orelse[:])
			walk(c, else_stmts[:], conds[:])
		case r == "switch":
			subject := select(d, stmt, spec_value(role, "subject"))
			for case_node in select(d, stmt, spec_value(role, "cases")) {
				cspec2, ok := d.p.cases[ntype(case_node)]
				if !ok do continue
				inner := select(d, case_node, spec_value(cspec2, "body"))
				stmts := statements_of(c, inner[:])
				inside: map[Key]bool
				for n in stmts do inside[key_of(n)] = true
				labels: [dynamic]Node
				for ch in named_of(case_node) do if !(key_of(ch) in inside) && !d.p.skip[ntype(ch)] do append(&labels, ch)
				parts: [dynamic]Node
				for n in subject do append(&parts, n)
				for n in labels do append(&parts, n)
				walk(c, stmts[:], with_cond(conds[:], Cond{kind = "case", node = case_node, parts = parts, polarity = true, labels = labels})[:])
			}
		case r == "try":
			inner := select(d, stmt, spec_value(role, "body"))
			stmts := statements_of(c, inner[:])
			walk(c, stmts[:], conds[:])
			for part in select(d, stmt, spec_value(role, "catches")) {
				cs, ok := d.p.catches[ntype(part)]
				if !ok do continue
				header := select(d, part, spec_value(cs, "header"))
				name_nodes := select(d, part, spec_value(cs, "name"))
				names := names_of(d, name_nodes[:])
				if len(names) > 0 do define(c, names[:], atom_of(ntype(part), header, key_of(part)), conds[:])
				known: map[Key]bool
				for n in header do known[key_of(n)] = true
				body_nodes := select(d, part, spec_value(cs, "body"))
				kept: [dynamic]Node
				for n in statements_of(c, body_nodes[:]) do if !(key_of(n) in known) do append(&kept, n)
				walk(c, kept[:], with_cond(conds[:], Cond{kind = "catch", node = part, parts = header, polarity = true})[:])
			}
			for part in select(d, stmt, spec_value(role, "finally")) {
				single := one(part)
				stmts2 := statements_of(c, single[:])
				walk(c, stmts2[:], conds[:])
			}
		case r == "with":
			with_items(c, stmt, role, conds[:])
			inner := select(d, stmt, spec_value(role, "body"))
			stmts := statements_of(c, inner[:])
			walk(c, stmts[:], conds[:])
		case r == "declare":
			declare(c, stmt, role, stmt, conds[:], false)
		case r == "define":
			picked := select(d, stmt, spec_value(role, "names"))
			names := names_of(d, picked[:])
			define(c, names[:], atom_of("", one(stmt), key_of(stmt)), conds[:])
		case r == "expr":
			for ch in named_of(stmt) {
				if d.p.skip[ntype(ch)] do continue
				expression(c, ch, stmt, conds[:], last)
				break
			}
		case r == "assign" || r == "update" || r == "call" || r == "yield":
			expression(c, stmt, stmt, conds[:], last)
		}
	}
	return conds
}

walk_if :: proc(c: ^Collector, chain: []Branch, other: []Node, start: []Cond) -> [dynamic]Cond {
	conds := copy_conds(start)
	b, rest := chain[0], chain[1:]
	if !b.has_test {
		walk(c, b.body[:], conds[:])
		return conds
	}
	yes := Cond{kind = "test", node = b.test, parts = one(b.test), polarity = true}
	walk(c, b.body[:], with_cond(conds[:], yes)[:])
	other_ends: bool
	if len(rest) > 0 {
		walk_if(c, rest, other, with_cond(conds[:], flipped(yes))[:])
		other_ends = terminates(c, other)
		for x in rest do if !terminates(c, x.body[:]) do other_ends = false
	} else {
		walk(c, other, with_cond(conds[:], flipped(yes))[:])
		other_ends = terminates(c, other)
	}
	then_ends := terminates(c, b.body[:])
	// After an early exit, the rest of the block runs only on the other branch.
	if then_ends && !other_ends {
		append(&conds, flipped(yes))
	} else if other_ends && !then_ends {
		append(&conds, yes)
	}
	return conds
}

with_items :: proc(c: ^Collector, stmt: Node, role: Spec, conds: []Cond) {
	d := c.d
	for item in select(d, stmt, spec_value(role, "items")) {
		inner := role_of(d, item)
		if inner != nil && core.get_str(inner, "role") == "declare" {
			declare(c, item, inner, stmt, conds, true, strings.concatenate({"with ", one_line(d, {item})}))
			continue
		}
		value := item
		has := true
		if core.map_has(role, "value") do value, has = first(d, item, spec_value(role, "value"))
		alias_nodes: [dynamic]Node
		if has {
			if a, ok := d.p.aliases[ntype(value)]; ok {
				alias_nodes = select(d, value, spec_value(a, "alias"))
				value, has = first(d, value, spec_value(a, "value"))
			}
		}
		// Entering a context manager runs its code: a connection, a file, a lock.
		if has && d.p.calls[ntype(value)] {
			root, ok := root_of(d, value)
			if !(ok && c.fresh[root]) do effect(c, item, stmt, conds, strings.concatenate({"with ", one_line(d, {item})}))
		}
		if len(alias_nodes) > 0 {
			names := names_of(d, alias_nodes[:])
			define(c, names[:], atom_of("", one(item), key_of(item)), conds)
		}
	}
}

// The definitions that `value` and `conds` depend on, in source order.
backward_slice :: proc(c: ^Collector, value: Node, has_value: bool, conds: []Cond) -> [dynamic]^Def {
	// ponytail: flow-insensitive. Each definition of a name counts, also one that a later
	// definition overwrites. Upgrade path: reaching definitions on a CFG.
	todo: map[string]bool
	if has_value do for k in names_read(c, {value}) do todo[k] = true
	for cond in conds do for k in names_read(c, cond.parts[:]) do todo[k] = true
	site_key := key_of(value) if has_value else Key{}
	done: map[string]bool
	found: map[int]^Def
	for len(todo) > 0 {
		name: string
		for k in todo {
			name = k
			break
		}
		delete_key(&todo, name)
		done[name] = true
		for item in c.defs[name] {
			if item.order in found || (has_value && item.atom.ident == site_key) do continue
			found[item.order] = item
			for k in item.uses do if !(k in done) do todo[k] = true
			for cond in item.conditions do for k in names_read(c, cond.parts[:]) do if !(k in done) do todo[k] = true
		}
	}
	orders: [dynamic]int
	for k in found do append(&orders, k)
	slice.sort(orders[:])
	out: [dynamic]^Def
	for o in orders do append(&out, found[o])
	return out
}

// ---------- scope ----------

// The fresh locals, the declared locals and the shared (global) names of a function.
scope_of :: proc(u: ^Unit) -> (fresh, declared, shared: map[string]bool) {
	// ponytail: no alias analysis, as in the Python port. Upgrade path: points-to analysis.
	d := u.doc
	values: map[string][dynamic]Maybe(Node)
	add_value :: proc(values: ^map[string][dynamic]Maybe(Node), name: string, v: Maybe(Node)) {
		list := values[name]
		append(&list, v)
		values[name] = list
	}
	for prm in params_of(d, u.node, u.spec) {
		is_shared := false
		for m in prm.modifiers do if d.p.shared_modifiers[m] do is_shared = true
		if is_shared do continue
		for n in prm.names {
			declared[text(d, n)] = true
			add_value(&values, text(d, n), nil)
		}
	}
	for node in own_nodes(d, u.node, u.spec) {
		role := role_of(d, node)
		r := core.get_str(role, "role")
		stale: [dynamic]string
		switch {
		case r == "declare":
			parent := core.node_parent(node)
			resource := len(select(d, node, spec_value(role, "resource"))) > 0 || (!core.node_is_null(parent) && role_name(d, parent) == "with")
			for decl in select(d, node, spec_value(role, "declarators")) {
				name_nodes := select(d, decl, spec_value(role, "name"))
				names := names_of(d, name_nodes[:])
				value, has := first(d, decl, spec_value(role, "value"))
				single := len(name_nodes) == 1 && d.p.identifiers[ntype(name_nodes[0])]
				for name in names {
					declared[name] = true
					if has do add_value(&values, name, value if single && !resource else nil)
				}
			}
		case r == "assign" && !core.get_bool(role, "augmented"):
			op := operator_of(d, node) if core.get_bool(role, "op") else "="
			if op != "=" && op != ":=" do continue
			lefts := select(d, node, spec_value(role, "left"))
			rights := select(d, node, spec_value(role, "right"))
			declares := op == ":=" || d.p.assign_declares
			for target in lefts {
				_, is_root := d.p.roots[ntype(target)]
				if d.p.identifiers[ntype(target)] {
					name := text(d, target)
					if declares do declared[name] = true
					add_value(&values, name, rights[0] if len(lefts) == 1 && len(rights) == 1 else nil)
				} else if !is_root {
					for name in names_of(d, {target}) {
						if declares do declared[name] = true
						add_value(&values, name, nil)
					}
				}
			}
		case r == "foreach":
			picked := select(d, node, spec_value(role, "left"))
			stale = names_of(d, picked[:])
		case r == "loop":
			picked := select(d, node, spec_value(role, "binds"))
			stale = names_of(d, picked[:])
		case r == "shared":
			for n in select(d, node, spec_value(role, "names")) do if d.p.identifiers[ntype(n)] do shared[text(d, n)] = true
		}
		if cs, ok := d.p.catches[ntype(node)]; ok {
			picked := select(d, node, spec_value(cs, "name"))
			for s in names_of(d, picked[:]) do append(&stale, s)
		}
		if a, ok := d.p.aliases[ntype(node)]; ok {
			picked := select(d, node, spec_value(a, "alias"))
			for s in names_of(d, picked[:]) do append(&stale, s)
		}
		if sel, ok := d.p.binders[ntype(node)]; ok {
			picked := select(d, node, sel)
			for s in names_of(d, picked[:]) do append(&stale, s)
		}
		for name in stale {
			declared[name] = true
			add_value(&values, name, nil)
		}
	}
	for name, vs in values {
		if len(vs) == 0 || shared[name] do continue
		all_fresh := true
		for v in vs {
			n, ok := v.?
			if !ok || !is_fresh(d, n) {
				all_fresh = false
				break
			}
		}
		if all_fresh do fresh[name] = true
	}
	for name in shared do delete_key(&declared, name)
	return
}

is_fresh :: proc(d: ^Doc, value: Node) -> bool {
	if d.p.fresh[ntype(value)] do return true
	if !d.p.calls[ntype(value)] do return false
	name, ok := callee_of(d, value)
	return ok && d.p.fresh_calls[name]
}

trivial :: proc(d: ^Doc, node: Node) -> bool {
	if d.p.empty[ntype(node)] do return core.named_child_count(node) == 0
	return d.p.literals[ntype(node)] || d.p.identifiers[ntype(node)]
}

// ---------- conditions ----------

Canon :: struct {
	test:     Node,
	polarity: bool,
	op:       string,
	has_op:   bool,
}

canonical :: proc(d: ^Doc, start: Node, start_polarity: bool) -> Canon {
	test, polarity := start, start_polarity
	for {
		t := ntype(test)
		if d.p.parens[t] && core.named_child_count(test) > 0 {
			test = core.named_child(test, 0)
			continue
		}
		if spec, ok := d.p.nots[t]; ok && (!core.map_has(spec, "op") || operator_of(d, test) == core.get_str(spec, "op")) {
			if inner, found := first(d, test, spec_value(spec, "arg")); found {
				test, polarity = inner, !polarity
				continue
			}
		}
		break
	}
	_, is_binary := d.p.binary[ntype(test)]
	if !is_binary do return Canon{test, polarity, "", false}
	op := operator_of(d, test)
	if neg, ok := d.p.negated_ops[op]; ok do return Canon{test, !polarity, neg, true}
	return Canon{test, polarity, op, true}
}

condition_tokens :: proc(n: ^Normalizer, cond: Cond) -> (bool, [dynamic]string) {
	d := n.d
	out: [dynamic]string
	if cond.kind != "test" {
		append(&out, ntype(cond.node))
		for part in cond.parts do for t in norm_tokens(n, part) do append(&out, t)
		return cond.polarity, out
	}
	cn := canonical(d, cond.node, cond.polarity)
	if spec, ok := d.p.binary[ntype(cn.test)]; ok && cn.has_op && cn.op != "" {
		left, has_left := first(d, cn.test, spec_value(spec, "left"))
		right, has_right := first(d, cn.test, spec_value(spec, "right"))
		if has_left && has_right {
			append(&out, ntype(cn.test))
			for t in norm_tokens(n, left) do append(&out, t)
			append(&out, cn.op)
			for t in norm_tokens(n, right) do append(&out, t)
			return cn.polarity, out
		}
	}
	return cn.polarity, norm_tokens(n, cn.test)
}

condition_text :: proc(d: ^Doc, cond: Cond) -> string {
	switch cond.kind {
	case "foreach":
		role := role_of(d, cond.node)
		left := select(d, cond.node, spec_value(role, "left"))
		right := select(d, cond.node, spec_value(role, "right"))
		return strings.concatenate({"for ", one_line(d, left[:]), " in ", one_line(d, right[:])})
	case "case":
		if len(cond.labels) == 0 do return "default"
		texts: [dynamic]string
		for l in cond.labels do append(&texts, one_line(d, {l}))
		return strings.concatenate({"case ", strings.join(texts[:], ", ")})
	case "catch":
		header := one_line(d, cond.parts[:])
		return strings.concatenate({"catch ", header if header != "" else "(any)"})
	}
	cn := canonical(d, cond.node, cond.polarity)
	if spec, ok := d.p.binary[ntype(cn.test)]; ok && cn.has_op {
		if inv, has_inv := d.p.inverse_ops[cn.op]; has_inv {
			left, has_left := first(d, cn.test, spec_value(spec, "left"))
			right, has_right := first(d, cn.test, spec_value(spec, "right"))
			if has_left && has_right {
				op := cn.op if cn.polarity else inv
				return strings.concatenate({"if ", one_line(d, {left}), " ", op, " ", one_line(d, {right})})
			}
		}
	}
	if cn.polarity do return strings.concatenate({"if ", one_line(d, {cn.test})})
	return strings.concatenate({"if not (", one_line(d, {cn.test}), ")"})
}

// The outputs of one function, each with its path conditions and slice.
outputs_of :: proc(u: ^Unit) -> []Output {
	if u.have_outputs do return u.outputs[:]
	d := u.doc
	c := collect(u)
	params := select(d, u.node, spec_value(u.spec, "params"))
	for s in c.sites {
		norm := Normalizer{d = d, ctx = u.ctx}
		for prm in params do norm_tokens(&norm, prm) // The parameters become v0, v1, ... in order.
		defs := backward_slice(c, s.value, s.has_value, s.conds[:])
		tokens: [dynamic]string
		for item in defs {
			for cond in item.conditions {
				own := false
				for x in s.conds do if same_cond(x, cond) do own = true
				if own do continue // The output's own path is in `conditions`.
				polarity, rendered := condition_tokens(&norm, cond)
				append(&tokens, "if" if polarity else "unless")
				for t in rendered do append(&tokens, t)
			}
			if item.atom.prefix != "" do append(&tokens, item.atom.prefix)
			for part in item.atom.parts do for t in norm_tokens(&norm, part) do append(&tokens, t)
		}
		append(&tokens, s.kind)
		if s.has_value {
			for t in norm_tokens(&norm, s.value) do append(&tokens, t)
		} else {
			append(&tokens, "void")
		}
		conditions: [dynamic]string
		wheres: [dynamic]string
		for cond in s.conds {
			polarity, rendered := condition_tokens(&norm, cond)
			append(&conditions, strings.concatenate({"" if polarity else "not ", strings.join(rendered[:], " ")}))
			append(&wheres, condition_text(d, cond))
		}
		where_ := strings.join(wheres[:], ", ")
		body := s.text
		if body == "" do body = one_line(d, {s.stmt}) if s.has_stmt else "return (implicit)"
		guard := len(s.conds) > 0 && len(defs) == 0 && (s.kind == "return" || s.kind == "raise") && (s.kind == "raise" || !s.has_value || trivial(d, s.value))
		lineno := (core.start_row(s.stmt) if s.has_stmt else core.end_row(u.node)) + 1
		append(&u.outputs, Output{kind = s.kind, conditions = conditions, tokens = tokens, guard = guard, text = strings.concatenate({where_, ": ", body}) if where_ != "" else body, lineno = lineno})
	}
	u.have_outputs = true
	return u.outputs[:]
}

// The constant values of a function, without its docstring: the first 40
// characters of each literal.
literal_values :: proc(u: ^Unit) -> map[string]int {
	d := u.doc
	out: map[string]int
	for n in own_nodes(d, u.node, u.spec) {
		if !d.p.literals[ntype(n)] || inside(n, u.ctx.skipped) do continue
		t := text(d, n)
		if utf8.rune_count_in_string(t) > 40 {
			count := 0
			for _, i in t {
				if count == 40 {
					t = t[:i]
					break
				}
				count += 1
			}
		}
		out[t] += 1
	}
	return out
}

@(private = "file")
inside :: proc(node: Node, keys: map[Key]bool) -> bool {
	current := node
	for !core.node_is_null(current) {
		if key_of(current) in keys do return true
		current = core.node_parent(current)
	}
	return false
}
