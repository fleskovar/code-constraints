// Julia support (`julia/parser.py`, `julia/rules_extract.py`,
// `julia/conformance.py`, `julia/fingerprint.py`).
//
// Functions are operations of their first argument's type. Tags are macros
// (`@sealed struct S end`); tree-sitter flattens stacked macros into siblings,
// so `unwrap_macros` scans the argument list for nested macros and the
// definition.
package lang_julia

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"
import ts_julia "deps:odin-tree-sitter/parsers/julia"

Node :: core.Node
text :: core.node_text
type_of :: core.node_type

SKIP_DIRS :: []string{".git", "docs", "deps", ".julia", "build", ".cdec_cache"}
SHIM_NAMES :: []string{"cdec_rules.lua", "cdec_rules.odin", "CdecRules.jl"}
TYPE_DEFS :: [][2]string{{"struct_definition", "struct"}, {"abstract_definition", "abstract"}, {"primitive_definition", "struct"}}
DEFINITION_TYPES :: []string{"struct_definition", "abstract_definition", "primitive_definition", "function_definition", "assignment", "const_statement", "macro_definition"}

is_type_def :: proc(t: string) -> bool {
	for p in TYPE_DEFS do if p[0] == t do return true
	return false
}

File :: struct {
	rel:    string,
	parsed: core.Parsed,
	pkg:    string,
	shim:   bool,
}

read_files :: proc(root: string) -> [dynamic]File {
	out: [dynamic]File
	for f in core.walk_source_files(root, {".jl"}, SKIP_DIRS, SHIM_NAMES) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		p := core.parse_with(ts_julia.tree_sitter_julia(), string(data))
		append(&out, File{rel = f.rel, parsed = p, pkg = core.package_from_rel(f.rel), shim = using_has_shim(p.root, p.source)})
	}
	return out
}

// ---------- rule macros ----------

using_has_shim :: proc(root: Node, src: string) -> bool {
	for n in core.stack_walk({root}) {
		t := type_of(n)
		if (t == "using_statement" || t == "import_statement") && strings.contains(text(n, src), "CdecRules") do return true
	}
	return false
}

@(private)
macro_rule_id :: proc(n: Node, src: string, shim: bool) -> string {
	if !shim do return ""
	ident, ok := core.child_of_type(n, "macro_identifier")
	if !ok do return ""
	// `Base.@kwdef`: a qualified macro is never one of our tags.
	if core.child_count(n) > 0 && type_of(core.children(n)[0]) == "identifier" do return ""
	spec := core.spec_by_julia_name(text(ident, src))
	return spec.id if spec != nil else ""
}

@(private)
Macro_Args :: struct {
	args:       [dynamic]string,
	kwargs:     core.Str_Map,
	nested:     [dynamic]Node,
	definition: Node,
	has_def:    bool,
}

@(private)
macro_args :: proc(n: Node, src: string) -> Macro_Args {
	out: Macro_Args
	arglist: Node
	found := false
	for c in core.children(n) {
		if t := type_of(c); t == "macro_argument_list" || t == "argument_list" {
			arglist, found = c, true
			break
		}
	}
	if !found do return out
	for c in core.named_children(arglist) {
		t := type_of(c)
		if t == "macrocall_expression" {
			append(&out.nested, c)
		} else if (t == "assignment" || t == "named_argument") && is_keyword(c) {
			named := core.named_children(c)
			if len(named) >= 2 {
				if name := text(named[0], src); name != "" do core.str_map_set(&out.kwargs, name, text(named[len(named) - 1], src))
			}
		} else if core.contains_str(DEFINITION_TYPES, t) {
			if !out.has_def do out.definition, out.has_def = c, true
		} else {
			append(&out.args, text(c, src))
		}
	}
	return out
}

// `reason="why"` is a keyword; `f(x::T) = x` is a definition.
@(private)
is_keyword :: proc(n: Node) -> bool {
	if type_of(n) == "named_argument" do return true
	return core.named_child_count(n) > 0 && type_of(core.named_child(n, 0)) == "identifier"
}

// Every macro around `n` peeled: its rules and the definition inside.
unwrap_macros :: proc(n: Node, src: string, shim: bool) -> (rules: [dynamic]core.Rule_Annotation, definition: Node, ok: bool) {
	if type_of(n) != "macrocall_expression" do return {}, n, true
	pending: [dynamic]Node
	append(&pending, n)
	has_def := false
	for len(pending) > 0 {
		cur := pending[0]
		ordered_remove(&pending, 0)
		if type_of(cur) != "macrocall_expression" do continue
		id := macro_rule_id(cur, src, shim)
		ma := macro_args(cur, src)
		if id != "" do append(&rules, core.Rule_Annotation{name = id, args = ma.args, kwargs = ma.kwargs})
		if ma.has_def && !has_def do definition, has_def = ma.definition, true
		for x in ma.nested do append(&pending, x)
	}
	if has_def && type_of(definition) == "macrocall_expression" {
		inner_rules, inner_def, inner_ok := unwrap_macros(definition, src, shim)
		for r in inner_rules do append(&rules, r)
		definition, has_def = inner_def, inner_ok
	}
	return rules, definition, has_def
}

// The non-catalog macros applied to `n`, sorted.
foreign_macros :: proc(n: Node, src: string, shim: bool) -> [dynamic]string {
	out: [dynamic]string
	pending: [dynamic]Node
	append(&pending, n)
	for len(pending) > 0 {
		cur := pending[0]
		ordered_remove(&pending, 0)
		if type_of(cur) != "macrocall_expression" do continue
		if ident, ok := core.child_of_type(cur, "macro_identifier"); ok && macro_rule_id(cur, src, shim) == "" {
			kids := core.children(cur)
			prefix := ""
			if len(kids) > 0 && type_of(kids[0]) == "identifier" do prefix = strings.concatenate({text(kids[0], src), "."})
			append(&out, strings.concatenate({prefix, text(ident, src)}))
		}
		ma := macro_args(cur, src)
		for x in ma.nested do append(&pending, x)
		if ma.has_def && type_of(ma.definition) == "macrocall_expression" do append(&pending, ma.definition)
	}
	slice.sort(out[:])
	return out
}

// ---------- parser ----------

@(private)
Pending :: struct {
	node:  Node,
	rules: [dynamic]core.Rule_Annotation,
	src:   string,
	pkg:   string,
	file:  string,
	scope: string,
}

parse_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("julia")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	classes: core.Receiver_Index(^core.Class)
	pending: [dynamic]Pending
	for f in read_files(project.root_path) {
		core.ensure_package(project, f.pkg, &index)
		visit_block(f.parsed.root, f.pkg, core.path_stem(f.rel), project, &index, &classes, &pending, f.parsed.source, f.rel, f.shim)
	}
	Module_Key :: struct {
		pkg, scope: string,
	}
	modules: map[Module_Key]^core.Class
	for p in pending {
		op, ok := operation(p.node, p.rules[:], p.src)
		if !ok do continue
		owner: ^core.Class
		found := false
		if len(op.parameters) > 0 && op.parameters[0].type != "" {
			if b := base_name(op.parameters[0].type); b != "" do owner, found = core.receiver_resolve(&classes, b, p.pkg)
		}
		if found {
			ordered_remove(&op.parameters, 0)
		} else {
			op.is_static = true
			key := Module_Key{p.pkg, p.scope}
			if existing, has := modules[key]; has {
				owner = existing
			} else {
				owner = core.new_class(p.scope, core.qualify(p.pkg, p.scope), "static")
				owner.location = core.Source_Location{file = p.file, start_line = 1, end_line = 1}
				owner.description = fmt.aprintf("Functions with no struct receiver, declared in %s.", p.file)
				append(&core.ensure_package(project, p.pkg, &index).classes, owner)
				modules[key] = owner
			}
		}
		append(&owner.operations, op)
		for d in body_type_refs(p.node, p.src) do append(&owner.dependencies, d)
		owner.dependencies = core.dedupe(owner.dependencies[:], owner.name)
	}
	return project, ""
}

@(private)
visit_block :: proc(parent: Node, pkg, scope: string, project: ^core.Project, index: ^map[string]^core.Package, classes: ^core.Receiver_Index(^core.Class), pending: ^[dynamic]Pending, src, file: string, shim: bool) {
	for child in core.named_children(parent) {
		rules, node, ok := unwrap_macros(child, src, shim)
		if !ok do continue
		t := type_of(node)
		if t == "module_definition" {
			nested := core.qualify(pkg, module_name(node, src))
			core.ensure_package(project, nested, index)
			visit_block(node, nested, scope, project, index, classes, pending, src, file, shim)
		} else if is_type_def(t) {
			cls := ingest_type(node, rules[:], pkg, src, file)
			if cls == nil do continue
			append(&core.ensure_package(project, pkg, index).classes, cls)
			core.receiver_put(classes, pkg, cls.name, cls)
		} else if t == "function_definition" || is_short_function(node) {
			append(pending, Pending{node, rules, src, pkg, file, scope})
		}
	}
}

module_name :: proc(n: Node, src: string) -> string {
	if ident, ok := core.child_of_type(n, "identifier"); ok do return text(ident, src)
	return "anon"
}

is_short_function :: proc(n: Node) -> bool {
	return type_of(n) == "assignment" && core.named_child_count(n) > 0 && type_of(core.named_child(n, 0)) == "call_expression"
}

@(private)
is_mutable :: proc(n: Node, src: string) -> bool {
	for c in core.children(n) do if type_of(c) == "mutable" || text(c, src) == "mutable" do return true
	return false
}

@(private)
ingest_type :: proc(node: Node, rules: []core.Rule_Annotation, pkg, src, file: string) -> ^core.Class {
	head, ok := core.child_of_type(node, "type_head")
	if !ok do return nil
	name, bases := type_head_parts(head, src)
	if name == "" do return nil
	kind := "abstract" if type_of(node) == "abstract_definition" else "struct"
	cls := core.new_class(name, core.qualify(pkg, name), kind)
	cls.bases = bases
	cls.location = core.Source_Location{file = file, start_line = core.start_line(node), end_line = core.end_line(node)}
	for r in rules do append(&cls.rules, r)
	readonly := !is_mutable(node, src)
	for member in core.named_children(node) {
		if core.same_node(member, head) do continue
		switch type_of(member) {
		case "typed_expression":
			fld, type_text := typed_parts(member, src)
			if fld != "" {
				append(&cls.attributes, core.Attribute{name = fld, type = type_text, visibility = visibility(fld), is_readonly = readonly})
				append(&cls.dependencies, base_name(type_text))
			}
		case "identifier":
			n := text(member, src)
			append(&cls.attributes, core.Attribute{name = n, visibility = visibility(n), is_readonly = readonly})
		case:
			if type_of(member) == "function_definition" || is_short_function(member) {
				inner_rules, inner, inner_ok := unwrap_macros(member, src, false)
				target := inner if inner_ok else member
				if op, op_ok := operation(target, inner_rules[:], src); op_ok do append(&cls.operations, op)
			}
		}
	}
	cls.dependencies = core.dedupe(cls.dependencies[:], cls.name)
	return cls
}

// `Invoice <: AbstractInvoice` -> (Invoice, [AbstractInvoice]).
type_head_parts :: proc(head: Node, src: string) -> (string, [dynamic]string) {
	bases: [dynamic]string
	if core.named_child_count(head) == 0 do return text(head, src), bases
	inner := core.named_child(head, 0)
	if type_of(inner) == "binary_expression" {
		parts: [dynamic]Node
		for c in core.named_children(inner) do if type_of(c) != "operator" do append(&parts, c)
		if len(parts) >= 2 {
			append(&bases, bare_type_name(parts[len(parts) - 1], src))
			return bare_type_name(parts[0], src), bases
		}
	}
	return bare_type_name(inner, src), bases
}

@(private)
bare_type_name :: proc(n: Node, src: string) -> string {
	if type_of(n) == "parametrized_type_expression" {
		if core.named_child_count(n) == 0 do return ""
		return text(core.named_child(n, 0), src)
	}
	return text(n, src)
}

@(private)
typed_parts :: proc(n: Node, src: string) -> (string, string) {
	named := core.named_children(n)
	if len(named) < 2 do return text(n, src), ""
	return text(named[0], src), text(named[len(named) - 1], src)
}

// The function `call_expression` and the return type of a definition.
@(private)
signature_parts :: proc(n: Node, src: string) -> (call: Node, ret: string, ok: bool) {
	if type_of(n) == "assignment" {
		if core.named_child_count(n) > 0 {
			first := core.named_child(n, 0)
			if type_of(first) == "call_expression" do return first, "", true
		}
		return {}, "", false
	}
	signature, has_sig := core.child_of_type(n, "signature")
	if !has_sig || core.named_child_count(signature) == 0 do return {}, "", false
	cur := core.named_child(signature, 0)
	for {
		switch type_of(cur) {
		case "call_expression":
			return cur, ret, true
		case "typed_expression":
			named := core.named_children(cur)
			if len(named) >= 2 do ret = text(named[len(named) - 1], src)
			if len(named) == 0 do return {}, ret, false
			cur = named[0]
		case "where_expression":
			if core.named_child_count(cur) == 0 do return {}, ret, false
			cur = core.named_child(cur, 0)
		case:
			return {}, ret, false
		}
	}
}

operation :: proc(n: Node, rules: []core.Rule_Annotation, src: string) -> (core.Operation, bool) {
	call, ret, ok := signature_parts(n, src)
	if !ok || core.named_child_count(call) == 0 do return {}, false
	op := core.Operation{name = text(core.named_child(call, 0), src), return_type = ret, visibility = .Public}
	for r in rules do append(&op.rules, r)
	if arglist, has := core.child_of_type(call, "argument_list"); has {
		for arg in core.named_children(arglist) {
			switch type_of(arg) {
			case "identifier":
				append(&op.parameters, core.Parameter{name = text(arg, src)})
			case "typed_expression":
				name, type_text := typed_parts(arg, src)
				append(&op.parameters, core.Parameter{name = name, type = type_text})
			case "named_argument":
				named := core.named_children(arg)
				prm := core.Parameter{}
				if len(named) >= 2 do prm.default = text(named[len(named) - 1], src)
				if len(named) > 0 && type_of(named[0]) == "typed_expression" {
					prm.name, prm.type = typed_parts(named[0], src)
				} else if len(named) > 0 {
					prm.name = text(named[0], src)
				}
				append(&op.parameters, prm)
			case "splat_expression":
				inner := text(core.named_child(arg, 0), src) if core.named_child_count(arg) > 0 else ""
				append(&op.parameters, core.Parameter{name = strings.concatenate({inner, "..."})})
			}
		}
	}
	return op, true
}

@(private)
body_type_refs :: proc(n: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	signature, has_sig := core.child_of_type(n, "signature")
	for child in core.named_children(n) {
		if has_sig && core.same_node(child, signature) do continue
		for x in core.stack_walk({child}) {
			if type_of(x) != "identifier" do continue
			t := text(x, src)
			if t != "" && core.first_is_upper(t) && !core.contains_str(out[:], t) do append(&out, t)
		}
	}
	return out
}

@(private)
visibility :: proc(name: string) -> core.Visibility {
	return .Private if strings.has_prefix(name, "_") else .Public
}

// `Vector{Invoice}` / `Main.Invoice` -> `Invoice`.
base_name :: proc(type_text: string) -> string {
	t := strings.trim_left(strings.trim_space(type_text), "^")
	if brace := strings.index_byte(t, '{'); brace >= 0 do t = t[:brace]
	return strings.trim_space(core.last_segment(t))
}

// ---------- scanning for the analyzer and the fingerprinter ----------

@(private)
Func_Entry :: struct {
	node: Node,
	src:  string,
	pkg:  string,
	file: string,
	shim: bool,
}

@(private)
Struct_Entry :: struct {
	node: Node,
	src:  string,
	qn:   string,
	file: string,
	shim: bool,
}

@(private)
scan :: proc(parent: Node, src, pkg, file: string, shim: bool, structs: ^core.Receiver_Index(string), struct_nodes: ^[dynamic]Struct_Entry, functions: ^[dynamic]Func_Entry) {
	for child in core.named_children(parent) {
		_, node, ok := unwrap_macros(child, src, shim)
		if !ok do continue
		t := type_of(node)
		if t == "module_definition" {
			scan(node, src, core.qualify(pkg, module_name(node, src)), file, shim, structs, struct_nodes, functions)
		} else if is_type_def(t) {
			head, has_head := core.child_of_type(node, "type_head")
			if !has_head do continue
			name, _ := type_head_parts(head, src)
			if name == "" do continue
			qn := core.qualify(pkg, name)
			core.receiver_put(structs, pkg, name, qn)
			append(struct_nodes, Struct_Entry{child, src, qn, file, shim})
		} else if t == "function_definition" || is_short_function(node) {
			append(functions, Func_Entry{child, src, pkg, file, shim})
		}
	}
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
	structs: core.Receiver_Index(string)
	struct_nodes: [dynamic]Struct_Entry
	functions: [dynamic]Func_Entry
	for f in read_files(root) do scan(f.parsed.root, f.parsed.source, f.pkg, f.rel, f.shim, &structs, &struct_nodes, &functions)
	findings: [dynamic]core.Finding
	for fe in functions {
		rules, definition, ok := unwrap_macros(fe.node, fe.src, fe.shim)
		if !ok do continue
		op, op_ok := operation(definition, rules[:], fe.src)
		if !op_ok do continue
		recv := base_name(op.parameters[0].type) if len(op.parameters) > 0 else ""
		owner_qn, has_owner := core.receiver_resolve(&structs, recv, fe.pkg)
		owner_name, receiver := "", ""
		if !has_owner {
			stem := core.path_stem(fe.file)
			owner_qn, owner_name = core.qualify(fe.pkg, stem), stem
		} else {
			owner_name = core.last_segment(owner_qn)
			receiver = op.parameters[0].name
		}
		owner_rules := class_rules[owner_qn]
		body := body_nodes(definition)
		core.check_constructions(constructions(body[:], fe.src, &project_classes)[:], owner_qn, owner_name, op.name, fe.file, rules[:], owner_rules[:], &factory, "@no_instantiation", &findings)
		if core.has_rule(owner_rules[:], "immutable") && receiver != "" {
			for a in receiver_assignments(body[:], receiver, fe.src) {
				append(&findings, core.Finding{rule = "immutable", qualified_name = owner_qn, message = fmt.aprintf("'%s' is tagged @immutable but '%s' reassigns field '%s'.", owner_qn, op.name, a.name), detail = fmt.aprintf("%s.%s", op.name, a.name), file = fe.file, line = a.line})
			}
		}
	}
	return findings
}

// The body of a definition, never its signature.
@(private)
body_nodes :: proc(definition: Node) -> [dynamic]Node {
	out: [dynamic]Node
	if signature, ok := core.child_of_type(definition, "signature"); ok {
		for c in core.named_children(definition) do if !core.same_node(c, signature) do append(&out, c)
		return out
	}
	named := core.named_children(definition)
	if type_of(definition) == "assignment" {
		if len(named) > 1 do for c in named[1:] do append(&out, c)
		return out
	}
	return named
}

@(private)
constructions :: proc(body: []Node, src: string, classes: ^map[string]bool) -> [dynamic]core.Named_Line {
	out: [dynamic]core.Named_Line
	for start in body {
		for n in core.stack_walk({start}) {
			if type_of(n) != "call_expression" || core.named_child_count(n) == 0 do continue
			name := base_name(text(core.named_child(n, 0), src))
			if name in classes do append(&out, core.Named_Line{name, core.start_line(n)})
		}
	}
	return out
}

@(private)
receiver_assignments :: proc(body: []Node, receiver, src: string) -> [dynamic]core.Named_Line {
	out: [dynamic]core.Named_Line
	for start in body {
		for n in core.stack_walk({start}) {
			if type_of(n) != "assignment" || core.named_child_count(n) == 0 do continue
			target := core.named_child(n, 0)
			if type_of(target) != "field_expression" do continue
			parts: [dynamic]Node
			for c in core.children(target) do if type_of(c) == "identifier" do append(&parts, c)
			if len(parts) >= 2 && text(parts[0], src) == receiver do append(&out, core.Named_Line{text(parts[len(parts) - 1], src), core.start_line(n)})
		}
	}
	return out
}

// ---------- fingerprints (Engine C) ----------

DIGEST_ALGO :: "jl-ts/1"

collect_lockables :: proc(root: string, include_docstrings: bool) -> [dynamic]core.Lock_Target {
	out: [dynamic]core.Lock_Target
	structs: core.Receiver_Index(string)
	struct_nodes: [dynamic]Struct_Entry
	functions: [dynamic]Func_Entry
	for f in read_files(core.absolute_path(root)) do scan(f.parsed.root, f.parsed.source, f.pkg, f.rel, f.shim, &structs, &struct_nodes, &functions)
	keep := include_docstrings
	for s in struct_nodes do append(&out, target({{s.node, s.src}}, s.qn, "class", s.file, s.shim, &keep))
	order: [dynamic]string
	groups: map[string][dynamic]core.Member
	Meta :: struct {
		file: string,
		shim: bool,
	}
	meta: map[string]Meta
	for fe in functions {
		rules, definition, ok := unwrap_macros(fe.node, fe.src, fe.shim)
		if !ok do continue
		op, op_ok := operation(definition, rules[:], fe.src)
		if !op_ok do continue
		owner := ""
		found := false
		if len(op.parameters) > 0 && op.parameters[0].type != "" {
			owner, found = core.receiver_resolve(&structs, base_name(op.parameters[0].type), fe.pkg)
		}
		if !found do owner = core.qualify(fe.pkg, core.path_stem(fe.file))
		name := fmt.aprintf("%s.%s", owner, op.name)
		if name not_in groups do append(&order, name)
		list := groups[name]
		append(&list, core.Member{fe.node, fe.src})
		groups[name] = list
		if name not_in meta do meta[name] = Meta{fe.file, fe.shim}
	}
	for name in order do append(&out, target(groups[name][:], name, "method", meta[name].file, meta[name].shim, &keep))
	return out
}

@(private)
target :: proc(members: []core.Member, name, kind, file: string, shim: bool, include_docstrings: ^bool) -> core.Lock_Target {
	t := core.Lock_Target{target = name, kind = kind, algo = DIGEST_ALGO, file = file, line = core.start_line(members[0].node)}
	definitions: [dynamic]core.Member
	for m in members {
		rules, definition, ok := unwrap_macros(m.node, m.source, shim)
		append(&definitions, core.Member{definition if ok else m.node, m.source})
		core.merge_lock_params(&t.params, &t.declared, rules[:])
	}
	macro_texts: [dynamic]string
	for m in members {
		fm := foreign_macros(m.node, m.source, shim)
		if j := strings.join(fm[:], ","); j != "" do append(&macro_texts, j)
	}
	slice.sort(macro_texts[:])
	base := core.digest_members(definitions[:], drop, include_docstrings)
	if len(macro_texts) == 0 {
		t.digest = base
	} else {
		t.digest = core.sha256_hex(strings.concatenate({base, "|macros:", strings.join(macro_texts[:], "|")}))
	}
	return t
}

@(private)
drop :: proc(n: Node, src: string, data: rawptr) -> bool {
	t := type_of(n)
	return (t == "line_comment" || t == "block_comment") && !(cast(^bool)data)^
}
