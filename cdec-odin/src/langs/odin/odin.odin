// Odin support (`odin/parser.py`, `odin/conformance.py`, `odin/fingerprint.py`).
//
// Procedures become operations of their receiver, the type of the first
// parameter, so the walk is two-phase: types first, then procedures. A
// procedure without a receiver lands on a `static` class named after its file.
package lang_odin

import "core:fmt"
import "core:strings"
import "cdec:core"
import ts_odin "deps:odin-tree-sitter/parsers/odin"

Node :: core.Node
text :: core.node_text
type_of :: core.node_type

SKIP_DIRS :: []string{".git", "build", "bin", "out", ".cdec_cache"}
SHIM_NAMES :: []string{"cdec_rules.lua", "cdec_rules.odin", "CdecRules.jl"}
TYPE_DECLS :: [][2]string{{"struct_declaration", "struct"}, {"enum_declaration", "enum"}, {"union_declaration", "class"}, {"bit_field_declaration", "struct"}}
TYPE_PREFIXES :: []string{"^", "[dynamic]", "[]", "*"}

type_decl_kind :: proc(t: string) -> (string, bool) {
	for pair in TYPE_DECLS do if pair[0] == t do return pair[1], true
	return "", false
}

File :: struct {
	rel:     string,
	parsed:  core.Parsed,
	pkg:     string,
}

read_files :: proc(root: string) -> [dynamic]File {
	out: [dynamic]File
	for f in core.walk_source_files(root, {".odin"}, SKIP_DIRS, SHIM_NAMES) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		p := core.parse_with(ts_odin.tree_sitter_odin(), string(data))
		append(&out, File{rel = f.rel, parsed = p, pkg = package_name(p.root, p.source, f.rel)})
	}
	return out
}

// The folder path, or the declared `package` for a file at the root.
package_name :: proc(root: Node, src, rel: string) -> string {
	if parts := core.rel_dir_parts(rel); len(parts) > 0 do return strings.join(parts, ".")
	for child in core.named_children(root) {
		if type_of(child) != "package_declaration" do continue
		if ident, ok := core.child_of_type(child, "identifier"); ok do return text(ident, src)
	}
	return "__root__"
}

strip_wrappers :: proc(type_text: string) -> string {
	t := strings.trim_space(type_text)
	changed := true
	for changed {
		changed = false
		for p in TYPE_PREFIXES {
			if strings.has_prefix(t, p) {
				t = strings.trim_space(t[len(p):])
				changed = true
			}
		}
	}
	return t
}

base_name :: proc(type_text: string) -> string {return core.last_segment(strip_wrappers(type_text))}

extract_rules :: proc(decl: Node, src: string) -> [dynamic]core.Rule_Annotation {
	return core.rules_before_node(decl, src)
}

parse_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("odin")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	classes: core.Receiver_Index(^core.Class)
	Pending :: struct {
		node:    Node,
		src:     string,
		pkg:     string,
		file:    string,
		stem:    string,
	}
	pending: [dynamic]Pending
	for f in read_files(project.root_path) {
		core.ensure_package(project, f.pkg, &index)
		for child in core.named_children(f.parsed.root) {
			if _, is_type := type_decl_kind(type_of(child)); is_type {
				cls := ingest_type(child, f.pkg, f.parsed.source, f.rel)
				if cls == nil do continue
				append(&core.ensure_package(project, f.pkg, &index).classes, cls)
				core.receiver_put(&classes, f.pkg, cls.name, cls)
			} else if type_of(child) == "procedure_declaration" {
				append(&pending, Pending{child, f.parsed.source, f.pkg, f.rel, core.path_stem(f.rel)})
			}
		}
	}
	// Phase 2: each procedure goes to its receiver or to its file's class.
	Module_Key :: struct {
		pkg, stem: string,
	}
	modules: map[Module_Key]^core.Class
	for p in pending {
		name_node, has_name := core.child_of_type(p.node, "identifier")
		proc_node, has_proc := core.child_of_type(p.node, "procedure")
		if !has_name || !has_proc do continue
		params := parameters(proc_node, p.src)
		owner, has_owner := core.receiver_resolve(&classes, receiver_name(params[:]), p.pkg)
		op := core.Operation {
			name        = text(name_node, p.src),
			return_type = return_type(proc_node, p.src),
			visibility  = visibility(p.node, p.src),
			is_static   = !has_owner,
			rules       = extract_rules(p.node, p.src),
		}
		start := 1 if has_owner else 0
		for prm in params[min(start, len(params)):] do append(&op.parameters, prm)
		if !has_owner {
			key := Module_Key{p.pkg, p.stem}
			if existing, ok := modules[key]; ok {
				owner = existing
			} else {
				owner = core.new_class(p.stem, core.qualify(p.pkg, p.stem), "static")
				owner.location = core.Source_Location{file = p.file, start_line = 1, end_line = 1}
				owner.description = fmt.aprintf("Package-scope procedures declared in %s.", p.file)
				append(&core.ensure_package(project, p.pkg, &index).classes, owner)
				modules[key] = owner
			}
		}
		append(&owner.operations, op)
		for d in body_type_refs(proc_node, p.src) do append(&owner.dependencies, d)
		owner.dependencies = core.dedupe(owner.dependencies[:], owner.name)
	}
	return project, ""
}

@(private)
ingest_type :: proc(node: Node, package_qn, src, file: string) -> ^core.Class {
	name_node, ok := core.child_of_type(node, "identifier")
	if !ok do return nil
	name := text(name_node, src)
	kind, _ := type_decl_kind(type_of(node))
	cls := core.new_class(name, core.qualify(package_qn, name), kind)
	cls.location = core.Source_Location{file = file, start_line = core.start_line(node), end_line = core.end_line(node)}
	cls.rules = extract_rules(node, src)
	switch type_of(node) {
	case "enum_declaration":
		started := false
		for c in core.children(node) {
			t := type_of(c)
			if t == "{" {
				started = true
				continue
			}
			if !started || t == "}" do continue
			if t == "identifier" do append(&cls.attributes, core.Attribute{name = text(c, src), type = cls.name, visibility = .Public, is_static = true, is_readonly = true})
		}
	case "union_declaration":
		for c in core.named_children(node) {
			if type_of(c) != "type" do continue
			variant := text(c, src)
			append(&cls.attributes, core.Attribute{name = variant, type = variant, visibility = .Public, is_static = true, is_readonly = true})
			append(&cls.dependencies, strip_wrappers(variant))
		}
	case:
		for fld in core.named_children(node) {
			if type_of(fld) != "field" do continue
			type_node, has_type := core.child_of_type(fld, "type")
			type_text := text(type_node, src) if has_type else ""
			embedded := false
			names: [dynamic]string
			for c in core.children(fld) {
				if type_of(c) == "using" || text(c, src) == "using" do embedded = true
				if type_of(c) == "identifier" do append(&names, text(c, src))
			}
			if embedded {
				if type_text != "" do append(&cls.bases, base_name(type_text))
				continue
			}
			for n in names do append(&cls.attributes, core.Attribute{name = n, type = type_text, visibility = .Public})
			if type_text != "" do append(&cls.dependencies, strip_wrappers(type_text))
		}
	}
	cls.dependencies = core.dedupe(cls.dependencies[:], cls.name)
	return cls
}

receiver_name :: proc(params: []core.Parameter) -> string {
	if len(params) == 0 do return ""
	b := strip_wrappers(params[0].type)
	return core.last_segment(b) if b != "" else ""
}

parameters :: proc(proc_node: Node, src: string) -> [dynamic]core.Parameter {
	out: [dynamic]core.Parameter
	params, ok := core.child_of_type(proc_node, "parameters")
	if !ok do return out
	for prm in core.named_children(params) {
		if type_of(prm) != "parameter" do continue
		type_node, has_type := core.child_of_type(prm, "type")
		type_text := text(type_node, src) if has_type else ""
		default := default_value(prm, src)
		any_name := false
		for c in core.children(prm) {
			if type_of(c) != "identifier" do continue
			any_name = true
			append(&out, core.Parameter{name = text(c, src), type = type_text, default = default})
		}
		if !any_name do append(&out, core.Parameter{name = "", type = type_text, default = default})
	}
	return out
}

@(private)
default_value :: proc(prm: Node, src: string) -> Maybe(string) {
	kids := core.children(prm)
	for c, i in kids {
		if type_of(c) == "=" || text(c, src) == "=" {
			for v in kids[i + 1:] do if core.is_named(v) do return text(v, src)
			return nil
		}
	}
	return nil
}

@(private)
return_type :: proc(proc_node: Node, src: string) -> string {
	seen_arrow := false
	for c in core.children(proc_node) {
		if type_of(c) == "->" || text(c, src) == "->" {
			seen_arrow = true
			continue
		}
		if seen_arrow && type_of(c) == "type" do return text(c, src)
	}
	return ""
}

@(private)
visibility :: proc(decl: Node, src: string) -> core.Visibility {
	if attrs, ok := core.child_of_type(decl, "attributes"); ok && strings.contains(text(attrs, src), "private") do return .Private
	return .Public
}

@(private)
body_type_refs :: proc(proc_node: Node, src: string) -> [dynamic]string {
	block, ok := core.child_of_type(proc_node, "block")
	if !ok do return {}
	return core.upper_identifiers({block}, src)
}

// ---------- conformance (Engine B) ----------

@(private = "file")
ALLOCATORS :: []string{"new", "make", "new_clone"}

analyze :: proc(root: string, project: ^core.Project) -> [dynamic]core.Finding {
	project_classes: map[string]bool
	class_rules: map[string][dynamic]core.Rule_Annotation
	for c in core.iter_classes(project) {
		project_classes[c.name] = true
		class_rules[c.qualified_name] = c.rules
	}
	factory := core.factory_index(project)
	files := read_files(root)
	structs: core.Receiver_Index(string)
	for f in files {
		for child in core.named_children(f.parsed.root) {
			if _, is_type := type_decl_kind(type_of(child)); !is_type do continue
			name_node, ok := core.child_of_type(child, "identifier")
			if !ok do continue
			name := text(name_node, f.parsed.source)
			core.receiver_put(&structs, f.pkg, name, core.qualify(f.pkg, name))
		}
	}
	findings: [dynamic]core.Finding
	for f in files {
		src := f.parsed.source
		for decl in core.named_children(f.parsed.root) {
			if type_of(decl) != "procedure_declaration" do continue
			name_node, has_name := core.child_of_type(decl, "identifier")
			proc_node, has_proc := core.child_of_type(decl, "procedure")
			if !has_name || !has_proc do continue
			block, has_block := core.child_of_type(proc_node, "block")
			if !has_block do continue
			name := text(name_node, src)
			params := parameters(proc_node, src)
			owner_qn, has_owner := core.receiver_resolve(&structs, receiver_name(params[:]), f.pkg)
			owner_name, receiver := "", ""
			if !has_owner {
				stem := core.path_stem(f.rel)
				owner_qn, owner_name = core.qualify(f.pkg, stem), stem
			} else {
				owner_name = core.last_segment(owner_qn)
				receiver = params[0].name if len(params) > 0 else ""
			}
			proc_rules := extract_rules(decl, src)
			owner_rules := class_rules[owner_qn]
			core.check_constructions(constructions(block, src)[:], owner_qn, owner_name, name, f.rel, proc_rules[:], owner_rules[:], &factory, "@cdec no_instantiation", &findings)
			if core.has_rule(owner_rules[:], "immutable") && receiver != "" {
				for a in receiver_assignments(block, receiver, src) {
					append(&findings, core.Finding{rule = "immutable", qualified_name = owner_qn, message = fmt.aprintf("'%s' is tagged @cdec immutable but '%s' reassigns field '%s'.", owner_qn, name, a.name), detail = fmt.aprintf("%s.%s", name, a.name), file = f.rel, line = a.line})
				}
			}
		}
	}
	return findings
}

@(private = "file")
constructions :: proc(block: Node, src: string) -> [dynamic]core.Named_Line {
	out: [dynamic]core.Named_Line
	for n in core.stack_walk({block}) {
		line := core.start_line(n)
		switch type_of(n) {
		case "struct":
			if ident, ok := core.child_of_type(n, "identifier"); ok do append(&out, core.Named_Line{text(ident, src), line})
		case "call_expression":
			callee, ok := core.child_of_type(n, "identifier")
			if !ok || !core.contains_str(ALLOCATORS, text(callee, src)) do continue
			args, has_args := core.child_of_type(n, "argument_list")
			if !has_args || core.named_child_count(args) == 0 do continue
			append(&out, core.Named_Line{strings.trim_left(text(core.named_child(args, 0), src), "^"), line})
		}
	}
	return out
}

@(private = "file")
receiver_assignments :: proc(block: Node, receiver, src: string) -> [dynamic]core.Named_Line {
	out: [dynamic]core.Named_Line
	for n in core.stack_walk({block}) {
		if type_of(n) != "assignment_statement" || core.named_child_count(n) == 0 do continue
		target := core.named_child(n, 0)
		if type_of(target) != "member_expression" do continue
		parts: [dynamic]Node
		for c in core.children(target) do if type_of(c) == "identifier" do append(&parts, c)
		if len(parts) >= 2 && text(parts[0], src) == receiver do append(&out, core.Named_Line{text(parts[len(parts) - 1], src), core.start_line(n)})
	}
	return out
}

// ---------- fingerprints (Engine C) ----------

DIGEST_ALGO :: "odin-ts/1"

collect_lockables :: proc(root: string, include_docstrings: bool) -> [dynamic]core.Lock_Target {
	out: [dynamic]core.Lock_Target
	files := read_files(core.absolute_path(root))
	structs: core.Receiver_Index(string)
	keep := include_docstrings
	for f in files {
		for child in core.named_children(f.parsed.root) {
			if _, is_type := type_decl_kind(type_of(child)); !is_type do continue
			name_node, ok := core.child_of_type(child, "identifier")
			if !ok do continue
			name := text(name_node, f.parsed.source)
			qn := core.qualify(f.pkg, name)
			core.receiver_put(&structs, f.pkg, name, qn)
			append(&out, core.comment_lock_target({{child, f.parsed.source}}, qn, "class", f.rel, DIGEST_ALGO, &keep))
		}
	}
	targets: [dynamic]string
	groups: map[string][dynamic]core.Member
	locations: map[string]string
	for f in files {
		src := f.parsed.source
		for child in core.named_children(f.parsed.root) {
			if type_of(child) != "procedure_declaration" do continue
			name_node, has_name := core.child_of_type(child, "identifier")
			proc_node, has_proc := core.child_of_type(child, "procedure")
			if !has_name || !has_proc do continue
			params := parameters(proc_node, src)
			owner, ok := core.receiver_resolve(&structs, receiver_name(params[:]), f.pkg)
			if !ok do owner = core.qualify(f.pkg, core.path_stem(f.rel))
			target := fmt.aprintf("%s.%s", owner, text(name_node, src))
			if target not_in groups do append(&targets, target)
			list := groups[target]
			append(&list, core.Member{child, src})
			groups[target] = list
			if target not_in locations do locations[target] = f.rel
		}
	}
	for t in targets do append(&out, core.comment_lock_target(groups[t][:], t, "method", locations[t], DIGEST_ALGO, &keep))
	return out
}

