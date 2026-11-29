// TypeScript and Svelte support (`typescript/parser.py`, `svelte/parser.py`).
// Both parse classes only: the two languages have no tag syntax, so there is
// no conformance analyzer and no fingerprinter.
package lang_typescript

import "core:fmt"
import "core:strings"
import "cdec:core"
import ts_tsx "deps:odin-tree-sitter/parsers/tsx"
import ts_ts "deps:odin-tree-sitter/parsers/typescript"

Node :: core.Node
text :: core.node_text
type_of :: core.node_type

SKIP_DIRS :: []string{"node_modules", ".git", "dist", "build", "out", ".next", ".svelte-kit", ".turbo", ".cache", "coverage"}
TS_SUFFIXES :: []string{".ts", ".tsx", ".mts", ".cts"}
CLASS_LIKE :: []string{"class_declaration", "abstract_class_declaration", "interface_declaration", "enum_declaration", "type_alias_declaration"}

Ctx :: struct {
	project: ^core.Project,
	index:   ^map[string]^core.Package,
	src:     string,
	file:    string,
}

// The `.ts` family without the `.d.ts` declaration files.
ts_files :: proc(root: string) -> [dynamic]core.Source_File {
	out: [dynamic]core.Source_File
	for f in core.walk_source_files(root, TS_SUFFIXES, SKIP_DIRS) {
		if strings.has_suffix(f.rel, ".d.ts") do continue
		append(&out, f)
	}
	return out
}

parse_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("typescript")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	for f in ts_files(project.root_path) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		lang := ts_tsx.tree_sitter_tsx() if strings.has_suffix(f.rel, ".tsx") else ts_ts.tree_sitter_typescript()
		p := core.parse_with(lang, string(data))
		pkg := core.package_from_rel(f.rel)
		core.ensure_package(project, pkg, &index)
		ctx := Ctx{project, &index, p.source, f.rel}
		for child in core.named_children(p.root) do visit_top_level(child, pkg, &ctx)
	}
	return project, ""
}

visit_top_level :: proc(node: Node, pkg: string, ctx: ^Ctx) {
	t := type_of(node)
	if t == "export_statement" {
		for c in core.named_children(node) do visit_top_level(c, pkg, ctx)
		return
	}
	if t == "expression_statement" && core.named_child_count(node) == 1 {
		visit_top_level(core.named_child(node, 0), pkg, ctx)
		return
	}
	if t == "internal_module" {
		visit_namespace(node, pkg, ctx)
		return
	}
	if core.contains_str(CLASS_LIKE, t) do ingest_class(node, pkg, ctx)
}

@(private)
visit_namespace :: proc(node: Node, parent_qn: string, ctx: ^Ctx) {
	name := "anon"
	for c in core.named_children(node) {
		if t := type_of(c); t == "identifier" || t == "nested_identifier" {
			name = text(c, ctx.src)
			break
		}
	}
	qn := name if parent_qn == "" || parent_qn == "__root__" else fmt.aprintf("%s.%s", parent_qn, name)
	core.ensure_package(ctx.project, qn, ctx.index)
	body, ok := core.named_child_of_type(node, "statement_block")
	if !ok do return
	for c in core.named_children(body) do visit_top_level(c, qn, ctx)
}

@(private)
ingest_class :: proc(node: Node, pkg: string, ctx: ^Ctx) {
	name_node := core.field(node, "name")
	if core.node_is_null(name_node) {
		n, ok := core.named_child_of_type(node, "type_identifier")
		if !ok do return
		name_node = n
	}
	src := ctx.src
	name := text(name_node, src)
	cls := core.new_class(name, core.qualify(pkg, name), kind_for(node))
	cls.bases = bases(node, src)
	cls.location = core.Source_Location{file = ctx.file, start_line = core.start_line(node), end_line = core.end_line(node)}
	cls.description = jsdoc_for(node, src)
	if type_of(node) == "type_alias_declaration" {
		value := core.field(node, "value")
		if !core.node_is_null(value) do append(&cls.attributes, core.Attribute{name = "_alias", type = text(value, src)})
	} else if body, ok := class_body(node); ok {
		for m in core.named_children(body) do ingest_member(m, cls, src)
	}
	append(&core.ensure_package(ctx.project, pkg, ctx.index).classes, cls)
}

@(private)
class_body :: proc(node: Node) -> (Node, bool) {
	for c in core.named_children(node) {
		switch type_of(c) {
		case "class_body", "interface_body", "enum_body", "object_type":
			return c, true
		}
	}
	b := core.field(node, "body")
	return b, !core.node_is_null(b)
}

@(private)
kind_for :: proc(node: Node) -> string {
	switch type_of(node) {
	case "interface_declaration", "type_alias_declaration":
		return "interface"
	case "enum_declaration":
		return "enum"
	case "abstract_class_declaration":
		return "abstract"
	}
	return "class"
}

@(private)
bases :: proc(node: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	clause_types :: proc(clause: Node, src: string, out: ^[dynamic]string) {
		for c in core.named_children(clause) {
			if t := strings.trim_space(text(c, src)); t != "" do append(out, t)
		}
	}
	for child in core.named_children(node) {
		switch type_of(child) {
		case "class_heritage":
			for sub in core.named_children(child) {
				if t := type_of(sub); t == "extends_clause" || t == "implements_clause" do clause_types(sub, src, &out)
			}
		case "extends_clause", "extends_type_clause", "implements_clause":
			clause_types(child, src, &out)
		}
	}
	return out
}

@(private)
ingest_member :: proc(node: Node, cls: ^core.Class, src: string) {
	switch type_of(node) {
	case "public_field_definition":
		append(&cls.attributes, attribute_from_field(node, src))
	case "property_signature":
		name := member_name(node, src)
		append(&cls.attributes, core.Attribute{name = name, type = annotation_of(node, src), visibility = visibility_for(node, name, src), is_readonly = core.has_child_type(node, "readonly")})
	case "method_definition", "method_signature", "abstract_method_signature":
		op := operation_from_method(node, src)
		if op.name == "constructor" {
			params := core.field(node, "parameters")
			if !core.node_is_null(params) {
				for p in core.named_children(params) {
					if a, ok := parameter_property(p, src); ok do append(&cls.attributes, a)
				}
			}
		}
		append(&cls.operations, op)
	case "property_identifier":
		append(&cls.attributes, core.Attribute{name = text(node, src), type = cls.name, visibility = .Public, is_static = true})
	case "enum_assignment":
		name := core.field(node, "name")
		value := core.field(node, "value")
		if !core.node_is_null(name) {
			a := core.Attribute{name = text(name, src), type = cls.name, visibility = .Public, is_static = true}
			if !core.node_is_null(value) do a.default = text(value, src)
			append(&cls.attributes, a)
		}
	}
}

@(private)
member_name :: proc(node: Node, src: string) -> string {
	n := core.field(node, "name")
	if core.node_is_null(n) {
		pi, ok := core.named_child_of_type(node, "property_identifier")
		if !ok do return ""
		n = pi
	}
	return text(n, src)
}

// The text of the first `type_annotation` child, without the colon.
annotation_of :: proc(node: Node, src: string) -> string {
	ta, ok := core.named_child_of_type(node, "type_annotation")
	return strip_type_annotation(text(ta, src)) if ok else ""
}

strip_type_annotation :: proc(t: string) -> string {
	s := strings.trim_space(t)
	if strings.has_prefix(s, ":") do s = strings.trim_space(s[1:])
	return s
}

@(private)
attribute_from_field :: proc(node: Node, src: string) -> core.Attribute {
	name := member_name(node, src)
	a := core.Attribute{name = name, type = annotation_of(node, src), visibility = visibility_for(node, name, src), is_static = core.has_child_type(node, "static"), is_readonly = core.has_child_type(node, "readonly")}
	value := core.field(node, "value")
	if !core.node_is_null(value) do a.default = text(value, src)
	return a
}

// `constructor(public name: string)`: a parameter with an accessibility
// modifier or `readonly` is also a field.
@(private)
parameter_property :: proc(p: Node, src: string) -> (core.Attribute, bool) {
	marker := false
	for c in core.children(p) do if t := type_of(c); t == "accessibility_modifier" || t == "readonly" do marker = true
	if !marker do return {}, false
	if t := type_of(p); t != "required_parameter" && t != "optional_parameter" do return {}, false
	name := ""
	for c in core.named_children(p) {
		if t := type_of(c); t == "identifier" || t == "shorthand_property_identifier_pattern" {
			name = text(c, src)
			break
		}
	}
	return core.Attribute{name = name, type = annotation_of(p, src), visibility = visibility_for(p, name, src), is_readonly = core.has_child_type(p, "readonly")}, true
}

@(private)
operation_from_method :: proc(node: Node, src: string) -> core.Operation {
	name := member_name(node, src)
	op := core.Operation{name = name, return_type = annotation_of(node, src), visibility = visibility_for(node, name, src), is_static = core.has_child_type(node, "static"), is_abstract = type_of(node) == "abstract_method_signature" || core.has_child_type(node, "abstract"), description = jsdoc_for(node, src)}
	params := core.field(node, "parameters")
	if !core.node_is_null(params) {
		for p in core.named_children(params) {
			if t := type_of(p); t == "required_parameter" || t == "optional_parameter" do append(&op.parameters, parameter_from(p, src))
		}
	}
	return op
}

parameter_from :: proc(p: Node, src: string) -> core.Parameter {
	name_node: Node
	has_name := false
	for c in core.named_children(p) {
		switch type_of(c) {
		case "identifier", "shorthand_property_identifier_pattern", "object_pattern", "array_pattern":
			if !has_name do name_node, has_name = c, true
		}
	}
	type_node, has_type := core.named_child_of_type(p, "type_annotation")
	prm := core.Parameter{name = text(name_node, src) if has_name else "", type = strip_type_annotation(text(type_node, src)) if has_type else ""}
	saw_type := !has_type
	for c in core.named_children(p) {
		if has_type && core.same_node(c, type_node) {
			saw_type = true
			continue
		}
		if has_name && core.same_node(c, name_node) do continue
		if t := type_of(c); saw_type && t != "type_annotation" && t != "accessibility_modifier" {
			prm.default = text(c, src)
			break
		}
	}
	return prm
}

@(private)
visibility_for :: proc(node: Node, name, src: string) -> core.Visibility {
	for c in core.children(node) {
		if type_of(c) != "accessibility_modifier" do continue
		switch strings.trim_space(text(c, src)) {
		case "private":
			return .Private
		case "protected":
			return .Protected
		case "public":
			return .Public
		}
	}
	if strings.has_prefix(name, "#") do return .Private
	if strings.has_prefix(name, "_") do return .Protected
	return .Public
}

// A `/** ... */` block directly above a declaration (or its `export`).
@(private)
jsdoc_for :: proc(node: Node, src: string) -> Maybe(string) {
	start := node
	parent := core.node_parent(node)
	prev := core.prev_sibling(node)
	if !core.node_is_null(parent) && type_of(parent) == "export_statement" && !core.node_is_null(prev) && type_of(prev) == "export" do start = parent
	sib := core.prev_sibling(start)
	for !core.node_is_null(sib) && type_of(sib) != "comment" && !core.is_named(sib) do sib = core.prev_sibling(sib)
	if core.node_is_null(sib) || type_of(sib) != "comment" do return nil
	raw := strings.trim_space(text(sib, src))
	if !strings.has_prefix(raw, "/**") do return nil
	body := strings.trim_suffix(raw[3:], "*/")
	lines: [dynamic]string
	for line in strings.split_lines(body) {
		s := strings.trim_space(line)
		if strings.has_prefix(s, "*") do s = strings.trim_space(s[1:])
		if strings.has_prefix(s, "@") do break
		if s != "" do append(&lines, s)
	}
	joined := strings.join(lines[:], " ")
	if joined == "" do return nil
	return joined
}
