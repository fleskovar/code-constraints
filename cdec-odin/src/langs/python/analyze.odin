package lang_python

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"

// ---------- conformance (Engine B, `python/conformance.py`) ----------

// Heuristic, as in the Python tool: a construction is a call whose callee is
// a project class or is capitalised; `allow` is the escape hatch.
analyze :: proc(root: string, project: ^core.Project) -> [dynamic]core.Finding {
	qn_by_name: map[string]string
	project_classes: map[string]bool
	for c in core.iter_classes(project) {
		qn_by_name[c.name] = c.qualified_name
		project_classes[c.name] = true
	}
	factory := core.factory_index(project)
	findings: [dynamic]core.Finding
	// The Python analyzer walks every file, with no skipped folders.
	for &f in read_files(root, skip = false) {
		src := f.parsed.source
		for def in definitions(f.parsed.root) {
			if type_of(def) == "class_definition" {
				analyze_class(def, f.rel, src, &f.imports, &qn_by_name, &project_classes, &factory, &findings)
			} else {
				frules := extract_rules(decorators(def)[:], src, &f.imports)
				noinst: Maybe([dynamic]string)
				if r, ok := core.last_rule(frules[:], "no-instantiation"); ok do noinst = allow_set(r)
				name := text(core.field(def, "name"), src)
				analyze_function(def, f.rel, src, name, "", false, noinst, false, &project_classes, &factory, &findings)
			}
		}
	}
	return findings
}

@(private = "file")
allow_set :: proc(r: core.Rule_Annotation) -> [dynamic]string {
	v, _ := core.str_map_get(r.kwargs, "allow")
	return core.literal_set(v)
}

@(private = "file")
analyze_class :: proc(cls: Node, file, src: string, im: ^Import_Map, qn_by_name: ^map[string]string, project_classes: ^map[string]bool, factory: ^map[string][dynamic]string, out: ^[dynamic]core.Finding) {
	crules := extract_rules(decorators(cls)[:], src, im)
	name := text(core.field(cls, "name"), src)
	class_qn := qn_by_name[name] if name in qn_by_name else name
	class_noinst: Maybe([dynamic]string)
	if r, ok := core.last_rule(crules[:], "no-instantiation"); ok do class_noinst = allow_set(r)
	immutable := core.has_rule(crules[:], "immutable")
	for member in definitions(core.field(cls, "body")) {
		if type_of(member) != "function_definition" do continue
		frules := extract_rules(decorators(member)[:], src, im)
		noinst := class_noinst
		if r, ok := core.last_rule(frules[:], "no-instantiation"); ok do noinst = allow_set(r)
		analyze_function(member, file, src, class_qn, name, true, noinst, immutable, project_classes, factory, out)
	}
}

@(private = "file")
analyze_function :: proc(fn: Node, file, src, owner_qn, owner_class: string, in_class: bool, noinst: Maybe([dynamic]string), immutable: bool, project_classes: ^map[string]bool, factory: ^map[string][dynamic]string, out: ^[dynamic]core.Finding) {
	fname := text(core.field(fn, "name"), src)
	body := stmts_of_block(core.field(fn, "body"))
	for s in body {
		for a in ast_walk(Ast{node = s.node}) {
			if a.kind != .Node || type_of(a.node) != "call" do continue
			callee := unwrap(core.field(a.node, "function"))
			name := ""
			switch type_of(callee) {
			case "identifier":
				name = text(callee, src)
			case "attribute":
				name = text(core.field(callee, "attribute"), src)
			}
			if name == "" do continue
			line := core.start_line(a.node)
			is_construction := name in project_classes || core.first_is_upper(name)
			if allow, has := noinst.?; has && is_construction && !core.contains_str(allow[:], name) {
				append(out, core.Finding{rule = "no-instantiation", qualified_name = owner_qn, message = fmt.aprintf("'%s.%s' is tagged @no_instantiation but constructs '%s'.", owner_qn, fname, name), detail = fmt.aprintf("%s->%s", fname, name), file = file, line = line})
			}
			if designated, ok := factory[name]; ok && !(in_class && core.contains_str(designated[:], owner_class)) {
				sorted := core.sorted_strings(designated[:])
				allowed := strings.join(sorted[:], ", ") if len(sorted) > 0 else "(none)"
				append(out, core.Finding{rule = "factory", qualified_name = owner_qn, message = fmt.aprintf("'%s.%s' constructs '%s' outside its designated factory (%s).", owner_qn, fname, name, allowed), detail = fmt.aprintf("%s->%s", fname, name), file = file, line = line})
			}
		}
	}
	if !immutable || fname == "__init__" do return
	for s in body {
		for a in ast_walk(Ast{node = s.node}) {
			n, is_assign := as_assignment(a)
			if !is_assign do continue
			targets: [dynamic]Node
			if type_of(n) == "assignment" {
				ts, _, _ := assignment_parts(n)
				targets = ts
			} else {
				append(&targets, core.field(n, "left"))
			}
			for t in targets {
				if field, ok := self_attr(t, src); ok {
					append(out, core.Finding{rule = "immutable", qualified_name = owner_qn, message = fmt.aprintf("'%s' is @immutable but '%s' reassigns field 'self.%s' outside __init__.", owner_qn, fname, field), detail = fmt.aprintf("%s.%s", fname, field), file = file, line = core.start_line(a.node)})
				}
			}
		}
	}
}

// ---------- fingerprints (Engine C) ----------

// The Python tool digests CPython's AST (`py-ast/1`). This port digests the
// tree-sitter tree, so it has its own algorithm id: a ledger written by the
// other tool reports `algo-mismatch` here, which asks for a re-baseline
// rather than claiming that the body changed.
DIGEST_ALGO :: "py-ts/1"

@(private = "file")
Fp_Ctx :: struct {
	src:                string,
	im:                 ^Import_Map,
	include_docstrings: bool,
}

collect_lockables :: proc(root: string, include_docstrings: bool) -> [dynamic]core.Lock_Target {
	out: [dynamic]core.Lock_Target
	for &f in read_files(core.absolute_path(root)) {
		parts := core.rel_dir_parts(f.rel)
		pkg := strings.join(parts, ".")
		stem := core.path_stem(f.rel)
		module := pkg if stem == "__init__" else (fmt.aprintf("%s.%s", pkg, stem) if pkg != "" else stem)
		ctx := Fp_Ctx{f.parsed.source, &f.imports, include_docstrings}
		collect_scope(f.parsed.root, pkg, module, false, f.rel, &ctx, &out)
	}
	return out
}

@(private = "file")
collect_scope :: proc(block: Node, class_prefix, func_prefix: string, in_class: bool, file: string, ctx: ^Fp_Ctx, out: ^[dynamic]core.Lock_Target) {
	order: [dynamic]string
	groups: map[string][dynamic]Node
	for def in definitions(block) {
		name := text(core.field(def, "name"), ctx.src)
		if name not_in groups do append(&order, name)
		list := groups[name]
		append(&list, def)
		groups[name] = list
	}
	for name in order {
		nodes := groups[name]
		is_class := type_of(nodes[0]) == "class_definition"
		target, kind := "", ""
		if is_class {
			target = name if class_prefix == "" else fmt.aprintf("%s.%s", class_prefix, name)
			kind = "class"
		} else {
			prefix := class_prefix if in_class else func_prefix
			target = name if prefix == "" else fmt.aprintf("%s.%s", prefix, name)
			kind = "method" if in_class else "function"
		}
		digests: [dynamic]string
		for n in nodes do append(&digests, core.sha256_hex(canonical_def(n, ctx)))
		slice.sort(digests[:])
		t := core.Lock_Target{target = target, kind = kind, algo = DIGEST_ALGO, file = file, line = core.start_line(nodes[0])}
		t.digest = digests[0] if len(digests) == 1 else core.sha256_hex(strings.concatenate({"group:", strings.join(digests[:], "|")}))
		for n in nodes {
			rules := extract_rules(decorators(n)[:], ctx.src, ctx.im)
			core.merge_lock_params(&t.params, &t.declared, rules[:])
		}
		append(out, t)
		if is_class {
			for n in nodes do collect_scope(core.field(n, "body"), target, target, true, file, ctx, out)
		}
	}
}

// The canonical text of a definition with its decorators: comments, lock
// tags and (by default) docstrings dropped. When no decorator is left, the
// wrapper goes too, so adding or removing `@locked` keeps the digest.
@(private = "file")
canonical_def :: proc(def: Node, ctx: ^Fp_Ctx) -> string {
	b := strings.builder_make()
	parent := core.node_parent(def)
	if !core.node_is_null(parent) && type_of(parent) == "decorated_definition" do write_node(&b, parent, ctx)
	else do write_node(&b, def, ctx)
	return strings.to_string(b)
}

@(private = "file")
write_node :: proc(b: ^strings.Builder, n: Node, ctx: ^Fp_Ctx) -> bool {
	t := type_of(n)
	if t == "comment" do return false
	if t == "decorator" && core.named_child_count(n) > 0 && is_lock_decorator(unwrap(core.named_child(n, 0)), ctx.src, ctx.im) do return false
	if t == "decorated_definition" {
		kept := false
		for c in core.named_children(n) {
			if type_of(c) == "decorator" && !(core.named_child_count(c) > 0 && is_lock_decorator(unwrap(core.named_child(c, 0)), ctx.src, ctx.im)) do kept = true
		}
		if !kept do return write_node(b, core.field(n, "definition"), ctx)
	}
	if t == "block" && !ctx.include_docstrings && is_docstring_holder(core.node_parent(n)) {
		return write_children(b, n, ctx, skip_docstring = true)
	}
	if core.child_count(n) == 0 {
		strings.write_byte(b, '(')
		if core.is_named(n) {
			strings.write_string(b, t)
			strings.write_byte(b, ' ')
		}
		strings.write_string(b, core.py_repr(strings.trim_space(text(n, ctx.src)), context.temp_allocator))
		strings.write_byte(b, ')')
		return true
	}
	return write_children(b, n, ctx, skip_docstring = false)
}

@(private = "file")
write_children :: proc(b: ^strings.Builder, n: Node, ctx: ^Fp_Ctx, skip_docstring: bool) -> bool {
	strings.write_byte(b, '(')
	strings.write_string(b, type_of(n))
	first_stmt := true
	for c in core.children(n) {
		if skip_docstring && core.is_named(c) && type_of(c) != "comment" {
			was_first := first_stmt
			first_stmt = false
			if was_first && is_docstring_stmt(c) do continue
		}
		mark := strings.builder_len(b^)
		strings.write_byte(b, ' ')
		if !write_node(b, c, ctx) do resize(&b.buf, mark)
	}
	strings.write_byte(b, ')')
	return true
}

@(private = "file")
is_docstring_holder :: proc(n: Node) -> bool {
	if core.node_is_null(n) do return false
	t := type_of(n)
	return t == "function_definition" || t == "class_definition"
}

@(private = "file")
is_docstring_stmt :: proc(n: Node) -> bool {
	if type_of(n) != "expression_statement" || core.named_child_count(n) != 1 do return false
	t := type_of(core.named_child(n, 0))
	return t == "string" || t == "concatenated_string"
}
