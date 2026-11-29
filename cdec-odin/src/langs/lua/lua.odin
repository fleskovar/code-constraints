// Lua support (`lua/parser.py`, `lua/conformance.py`, `lua/fingerprint.py`).
//
// A table becomes a class when it has a method, a `T.__index`, a metatable
// base or a `---@cdec` tag. Classes are file-scoped. Free functions land on a
// `static` class named after the file.
package lang_lua

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"
import ts_lua "deps:odin-tree-sitter/parsers/lua"

Node :: core.Node
text :: core.node_text
type_of :: core.node_type

SKIP_DIRS :: []string{".git", "node_modules", "build", "out", ".luarocks", ".cdec_cache"}
SHIM_NAMES :: []string{"cdec_rules.lua", "cdec_rules.odin", "CdecRules.jl"}
METAFIELDS :: []string{"__index", "__newindex", "__call", "__tostring", "__eq", "__lt", "__le", "__add", "__sub", "__mul", "__div", "__mod", "__pow", "__unm", "__len", "__concat", "__gc", "__close", "__mode", "__name", "__metatable"}
CONSTRUCTOR_NAMES :: []string{"new", "create", "init", "_init", "_new"}
FUNC_TARGETS :: []string{"identifier", "dot_index_expression", "method_index_expression"}

File :: struct {
	rel:    string,
	parsed: core.Parsed,
	pkg:    string,
}

read_files :: proc(root: string) -> [dynamic]File {
	out: [dynamic]File
	for f in core.walk_source_files(root, {".lua"}, SKIP_DIRS, SHIM_NAMES) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		p := core.parse_with(ts_lua.tree_sitter_lua(), string(data))
		append(&out, File{rel = f.rel, parsed = p, pkg = core.package_from_rel(f.rel)})
	}
	return out
}

@(private)
Candidate :: struct {
	name:           string,
	decl_nodes:     [dynamic]Node,
	base:           string,
	self_indexed:   bool,
	operations:     [dynamic]core.Operation,
	static_attrs:   [dynamic]core.Attribute,
	instance_attrs: [dynamic]string,
	deps:           [dynamic]string,
	line:           int,
}

@(private)
Candidates :: struct {
	order: [dynamic]string,
	by:    map[string]^Candidate,
}

@(private)
candidate :: proc(c: ^Candidates, name: string, node: Node) -> ^Candidate {
	if existing, ok := c.by[name]; ok do return existing
	cand := new(Candidate)
	cand.name = name
	cand.line = core.start_line(node)
	c.by[name] = cand
	append(&c.order, name)
	return cand
}

parse_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("lua")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	for f in read_files(project.root_path) {
		src := f.parsed.source
		core.ensure_package(project, f.pkg, &index)
		cands: Candidates
		free_functions: [dynamic]core.Operation
		free_deps: [dynamic]string
		for stmt in core.named_children(f.parsed.root) {
			switch type_of(stmt) {
			case "variable_declaration":
				if assign, ok := inner_assignment(stmt); ok do visit_assignment(assign, stmt, src, &cands)
			case "assignment_statement":
				visit_assignment(stmt, stmt, src, &cands)
			case "function_declaration":
				visit_function(stmt, src, &cands, &free_functions, &free_deps)
			case "function_call":
				visit_setmetatable_call(stmt, src, &cands)
			}
		}
		pkg := core.ensure_package(project, f.pkg, &index)
		for name in cands.order {
			if cls := to_class(cands.by[name], f.pkg, src, f.rel); cls != nil do append(&pkg.classes, cls)
		}
		if len(free_functions) > 0 {
			stem := core.path_stem(f.rel)
			cls := core.new_class(stem, core.qualify(f.pkg, stem), "static")
			cls.operations = free_functions
			cls.location = core.Source_Location{file = f.rel, start_line = 1, end_line = 1}
			cls.description = fmt.aprintf("File-scope functions declared in %s.", f.rel)
			cls.dependencies = core.dedupe(free_deps[:], stem)
			append(&pkg.classes, cls)
		}
	}
	return project, ""
}

inner_assignment :: proc(decl: Node) -> (Node, bool) {
	return core.named_child_of_type(decl, "assignment_statement")
}

@(private)
visit_assignment :: proc(assign, tag_node: Node, src: string, cands: ^Candidates) {
	targets, ok := core.named_child_of_type(assign, "variable_list")
	if !ok do return
	values, has_values := core.named_child_of_type(assign, "expression_list")
	value_list: [dynamic]Node
	if has_values do value_list = core.named_children(values)
	for target, i in core.named_children(targets) {
		value: Node
		has_value := i < len(value_list)
		if has_value do value = value_list[i]
		switch type_of(target) {
		case "identifier":
			if has_value && is_table_like(value) {
				cand := candidate(cands, text(target, src), tag_node)
				append(&cand.decl_nodes, tag_node)
				if base := metatable_base(value, src); base != "" do cand.base = base
			}
		case "dot_index_expression":
			owner, fld := dot_parts(target, src)
			if owner == "" || fld == "" do continue
			cand := candidate(cands, owner, tag_node)
			if fld == "__index" {
				cand.self_indexed = true
				append(&cand.decl_nodes, tag_node)
				continue
			}
			if core.contains_str(METAFIELDS, fld) do continue
			attr := core.Attribute{name = fld, visibility = visibility(fld), is_static = true}
			if has_value do attr.default = text(value, src)
			append(&cand.static_attrs, attr)
		}
	}
}

@(private)
visit_setmetatable_call :: proc(stmt: Node, src: string, cands: ^Candidates) {
	callee, ok := core.named_child_of_type(stmt, "identifier")
	if !ok || text(callee, src) != "setmetatable" do return
	args, has_args := core.named_child_of_type(stmt, "arguments")
	if !has_args do return
	named := core.named_children(args)
	if len(named) < 2 || type_of(named[0]) != "identifier" do return
	if base := index_field(named[1], src); base != "" do candidate(cands, text(named[0], src), stmt).base = base
}

func_target :: proc(node: Node) -> (Node, bool) {
	for c in core.children(node) do if core.contains_str(FUNC_TARGETS, type_of(c)) do return c, true
	return {}, false
}

@(private)
visit_function :: proc(node: Node, src: string, cands: ^Candidates, free_functions: ^[dynamic]core.Operation, free_deps: ^[dynamic]string) {
	target, ok := func_target(node)
	if !ok do return
	deps := body_type_refs(node, src)
	if type_of(target) == "identifier" {
		append(free_functions, operation(node, text(target, src), true, src))
		for d in deps do append(free_deps, d)
		return
	}
	owner, name := dot_parts(target, src)
	if owner == "" || name == "" do return
	is_static := type_of(target) == "dot_index_expression"
	cand := candidate(cands, owner, node)
	append(&cand.operations, operation(node, name, is_static, src))
	for d in deps do append(&cand.deps, d)
	for fld in self_fields(node, src) do append(&cand.instance_attrs, fld)
}

@(private)
to_class :: proc(cand: ^Candidate, package_qn, src, file: string) -> ^core.Class {
	rules := rules_for_statements(cand.decl_nodes[:], src)
	if !(len(cand.operations) > 0 || cand.self_indexed || cand.base != "" || len(rules) > 0) do return nil
	cls := core.new_class(cand.name, core.qualify(package_qn, cand.name), "class")
	known: [dynamic]string
	for a in cand.static_attrs {
		append(&cls.attributes, a)
		append(&known, a.name)
	}
	for fld in cand.instance_attrs {
		if core.contains_str(known[:], fld) do continue
		append(&known, fld)
		append(&cls.attributes, core.Attribute{name = fld, visibility = visibility(fld)})
	}
	cls.operations = cand.operations
	if cand.base != "" do append(&cls.bases, cand.base)
	cls.location = core.Source_Location{file = file, start_line = cand.line, end_line = cand.line}
	cls.rules = rules
	cls.dependencies = core.dedupe(cand.deps[:], cand.name)
	return cls
}

@(private)
operation :: proc(node: Node, name: string, is_static: bool, src: string) -> core.Operation {
	op := core.Operation{name = name, visibility = visibility(name), is_static = is_static, rules = core.rules_before_node(node, src)}
	if params, ok := core.child_of_type(node, "parameters"); ok {
		for c in core.named_children(params) {
			if type_of(c) == "identifier" do append(&op.parameters, core.Parameter{name = text(c, src)})
			else if type_of(c) == "vararg_expression" do append(&op.parameters, core.Parameter{name = "..."})
		}
	}
	return op
}

@(private)
is_table_like :: proc(v: Node) -> bool {
	if type_of(v) == "table_constructor" do return true
	return type_of(v) == "function_call" && core.child_count(v) > 0
}

is_setmetatable :: proc(v: Node, src: string) -> bool {
	if type_of(v) != "function_call" do return false
	callee, ok := core.named_child_of_type(v, "identifier")
	return ok && text(callee, src) == "setmetatable"
}

@(private)
metatable_base :: proc(v: Node, src: string) -> string {
	if !is_setmetatable(v, src) do return ""
	args, ok := core.named_child_of_type(v, "arguments")
	if !ok do return ""
	named := core.named_children(args)
	return index_field(named[1], src) if len(named) >= 2 else ""
}

@(private)
index_field :: proc(table: Node, src: string) -> string {
	if type_of(table) == "identifier" do return text(table, src)
	if type_of(table) != "table_constructor" do return ""
	for entry in core.named_children(table) {
		if type_of(entry) != "field" do continue
		parts := core.named_children(entry)
		if len(parts) >= 2 && text(parts[0], src) == "__index" do return text(parts[1], src)
	}
	return ""
}

// `T.m` / `T:m` -> (T, m). Nested paths keep the last two hops.
dot_parts :: proc(node: Node, src: string) -> (string, string) {
	idents: [dynamic]Node
	for c in core.named_children(node) {
		if t := type_of(c); t == "identifier" || t == "dot_index_expression" do append(&idents, c)
	}
	if len(idents) < 2 do return "", ""
	owner := text(idents[0], src)
	return core.last_segment(owner), text(idents[len(idents) - 1], src)
}

// `self.x = ...` targets anywhere in the body, in source order.
@(private)
self_fields :: proc(node: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	block, ok := core.child_of_type(node, "block")
	if !ok do return out
	walk :: proc(n: Node, src: string, out: ^[dynamic]string) {
		if type_of(n) == "assignment_statement" {
			if targets, ok := core.named_child_of_type(n, "variable_list"); ok {
				for t in core.named_children(targets) {
					if type_of(t) != "dot_index_expression" do continue
					owner, fld := dot_parts(t, src)
					if owner == "self" && fld != "" && !core.contains_str(out[:], fld) do append(out, fld)
				}
			}
		}
		for c in core.children(n) do walk(c, src, out)
	}
	walk(block, src, &out)
	return out
}

@(private)
body_type_refs :: proc(node: Node, src: string) -> [dynamic]string {
	block, ok := core.child_of_type(node, "block")
	if !ok do return {}
	return core.upper_identifiers({block}, src)
}

@(private)
visibility :: proc(name: string) -> core.Visibility {
	return .Private if strings.has_prefix(name, "_") else .Public
}

// The tags above every statement that declares one table, without duplicates.
rules_for_statements :: proc(nodes: []Node, src: string) -> [dynamic]core.Rule_Annotation {
	out: [dynamic]core.Rule_Annotation
	for n in nodes {
		for r in core.rules_before_node(n, src) do if !core.rules_contain(out[:], r) do append(&out, r)
	}
	return out
}

// ---------- conformance (Engine B) ----------

analyze :: proc(root: string, project: ^core.Project) -> [dynamic]core.Finding {
	project_classes: map[string]bool
	class_rules: map[string][dynamic]core.Rule_Annotation
	for c in core.iter_classes(project) {
		project_classes[c.name] = true
		class_rules[c.qualified_name] = c.rules
	}
	factory := core.factory_index(project)
	findings: [dynamic]core.Finding
	for f in read_files(root) {
		src := f.parsed.source
		for node in core.named_children(f.parsed.root) {
			if type_of(node) != "function_declaration" do continue
			target, ok := func_target(node)
			if !ok do continue
			block, has_block := core.child_of_type(node, "block")
			if !has_block do continue
			owner_name, name := "", ""
			if type_of(target) == "identifier" {
				owner_name, name = core.path_stem(f.rel), text(target, src)
			} else {
				owner_name, name = dot_parts(target, src)
				if owner_name == "" || name == "" do continue
			}
			owner_qn := core.qualify(f.pkg, owner_name)
			func_rules := core.rules_before_node(node, src)
			owner_rules := class_rules[owner_qn]
			core.check_constructions(constructions(block, src, &project_classes)[:], owner_qn, owner_name, name, f.rel, func_rules[:], owner_rules[:], &factory, "@cdec no_instantiation", &findings)
			if core.has_rule(owner_rules[:], "immutable") && !core.contains_str(CONSTRUCTOR_NAMES, name) {
				for a in self_assignments(block, src) {
					append(&findings, core.Finding{rule = "immutable", qualified_name = owner_qn, message = fmt.aprintf("'%s' is tagged @cdec immutable but '%s' reassigns field 'self.%s'.", owner_qn, name, a.name), detail = fmt.aprintf("%s.%s", name, a.name), file = f.rel, line = a.line})
				}
			}
		}
	}
	return findings
}

@(private)
constructions :: proc(block: Node, src: string, classes: ^map[string]bool) -> [dynamic]core.Named_Line {
	out: [dynamic]core.Named_Line
	for n in core.stack_walk({block}) {
		if type_of(n) != "function_call" || core.named_child_count(n) == 0 do continue
		line := core.start_line(n)
		callee := core.named_child(n, 0)
		ct := type_of(callee)
		if ct == "dot_index_expression" || ct == "method_index_expression" {
			owner, member := dot_parts(callee, src)
			if owner in classes && core.contains_str(CONSTRUCTOR_NAMES, member) do append(&out, core.Named_Line{owner, line})
			continue
		}
		if ct == "identifier" && text(callee, src) == "setmetatable" {
			args, ok := core.named_child_of_type(n, "arguments")
			if !ok do continue
			named := core.named_children(args)
			if len(named) >= 2 && type_of(named[1]) == "identifier" {
				mt := text(named[1], src)
				if mt in classes do append(&out, core.Named_Line{mt, line})
			}
		}
	}
	return out
}

@(private)
self_assignments :: proc(block: Node, src: string) -> [dynamic]core.Named_Line {
	out: [dynamic]core.Named_Line
	for n in core.stack_walk({block}) {
		if type_of(n) != "assignment_statement" do continue
		targets, ok := core.named_child_of_type(n, "variable_list")
		if !ok do continue
		for t in core.named_children(targets) {
			if type_of(t) != "dot_index_expression" do continue
			owner, fld := dot_parts(t, src)
			if owner == "self" && fld != "" do append(&out, core.Named_Line{fld, core.start_line(n)})
		}
	}
	return out
}

// ---------- fingerprints (Engine C) ----------

DIGEST_ALGO :: "lua-ts/1"

collect_lockables :: proc(root: string, include_docstrings: bool) -> [dynamic]core.Lock_Target {
	out: [dynamic]core.Lock_Target
	keep := include_docstrings
	for f in read_files(core.absolute_path(root)) {
		src := f.parsed.source
		// Table -> the statements that declare it; its own tags come from these.
		decl_order: [dynamic]string
		declarations: map[string][dynamic]Node
		Method_Key :: struct {
			table, name: string,
		}
		method_order: [dynamic]Method_Key
		methods: map[Method_Key][dynamic]Node
		marked: map[string]bool
		free_order: [dynamic]string
		free: map[string][dynamic]Node
		add_decl :: proc(order: ^[dynamic]string, m: ^map[string][dynamic]Node, name: string, n: Maybe(Node)) {
			if name not_in m do append(order, name)
			list := m[name]
			if node, ok := n.?; ok do append(&list, node)
			m[name] = list
		}
		for stmt in core.named_children(f.parsed.root) {
			if type_of(stmt) == "function_declaration" {
				target, ok := func_target(stmt)
				if !ok do continue
				if type_of(target) == "identifier" {
					add_decl(&free_order, &free, text(target, src), stmt)
					continue
				}
				owner, name := dot_parts(target, src)
				if owner != "" && name != "" {
					add_decl(&decl_order, &declarations, owner, nil)
					key := Method_Key{owner, name}
					if key not_in methods do append(&method_order, key)
					list := methods[key]
					append(&list, stmt)
					methods[key] = list
				}
				continue
			}
			assign: Node
			has_assign := false
			if type_of(stmt) == "variable_declaration" {
				assign, has_assign = inner_assignment(stmt)
			} else if type_of(stmt) == "assignment_statement" {
				assign, has_assign = stmt, true
			}
			if !has_assign do continue
			for at in assigned_tables(assign, src) {
				add_decl(&decl_order, &declarations, at.name, stmt)
				if at.marker do marked[at.name] = true
			}
		}
		for table in decl_order {
			decls := declarations[table]
			member_nodes: [dynamic]Node
			for key in method_order do if key.table == table do for n in methods[key] do append(&member_nodes, n)
			rule_count := 0
			for d in decls do rule_count += len(core.rules_before_node(d, src))
			if !(len(member_nodes) > 0 || table in marked || rule_count > 0) do continue
			statements: [dynamic]Node
			for d in decls do append(&statements, d)
			for n in member_nodes do append(&statements, n)
			slice.sort_by(statements[:], proc(a, b: Node) -> bool {return core.start_byte(a) < core.start_byte(b)})
			members: [dynamic]core.Member
			for s in statements do append(&members, core.Member{s, src})
			tags: [dynamic]core.Member
			for d in decls do append(&tags, core.Member{d, src})
			append(&out, core.comment_lock_target(members[:], core.qualify(f.pkg, table), "class", f.rel, DIGEST_ALGO, &keep, tags[:]))
		}
		for key in method_order {
			members: [dynamic]core.Member
			for n in methods[key] do append(&members, core.Member{n, src})
			append(&out, core.comment_lock_target(members[:], fmt.aprintf("%s.%s", core.qualify(f.pkg, key.table), key.name), "method", f.rel, DIGEST_ALGO, &keep))
		}
		stem := core.path_stem(f.rel)
		for name in free_order {
			members: [dynamic]core.Member
			for n in free[name] do append(&members, core.Member{n, src})
			append(&out, core.comment_lock_target(members[:], fmt.aprintf("%s.%s", core.qualify(f.pkg, stem), name), "function", f.rel, DIGEST_ALGO, &keep))
		}
	}
	return out
}

@(private)
Assigned :: struct {
	name:   string,
	marker: bool,
}

// The tables an assignment contributes to, and whether it is class evidence.
@(private)
assigned_tables :: proc(assign: Node, src: string) -> [dynamic]Assigned {
	out: [dynamic]Assigned
	targets, ok := core.named_child_of_type(assign, "variable_list")
	if !ok do return out
	values, has_values := core.named_child_of_type(assign, "expression_list")
	value_list: [dynamic]Node
	if has_values do value_list = core.named_children(values)
	for target, i in core.named_children(targets) {
		switch type_of(target) {
		case "identifier":
			marker := i < len(value_list) && is_setmetatable(value_list[i], src)
			append(&out, Assigned{text(target, src), marker})
		case "dot_index_expression":
			owner, fld := dot_parts(target, src)
			if owner != "" do append(&out, Assigned{owner, fld == "__index"})
		}
	}
	return out
}
