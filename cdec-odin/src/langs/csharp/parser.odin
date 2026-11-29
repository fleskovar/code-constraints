// C# support: the UML parser (`csharp/parser.py`), the rule-tag recogniser
// (`csharp/rules_extract.py`), the conformance analyzer (`csharp/conformance.py`)
// and the lock fingerprinter (`csharp/fingerprint.py`).
//
// A syntactic parse: inheritance through a `using` alias shows the alias.
package lang_csharp

import "core:fmt"
import "core:strings"
import "cdec:core"
import ts_cs "deps:odin-tree-sitter/parsers/c_sharp"

SKIP_DIRS :: []string{"bin", "obj", ".git", "packages", "TestResults"}

CLASS_LIKE :: []string{"class_declaration", "interface_declaration", "struct_declaration", "record_declaration", "record_struct_declaration", "enum_declaration"}

Node :: core.Node

text :: core.node_text
type_of :: core.node_type

parse :: proc(source: string) -> core.Parsed {
	return core.parse_with(ts_cs.tree_sitter_c_sharp(), source)
}

File :: struct {
	rel:    string,
	parsed: core.Parsed,
	shim:   bool,
}

// Every `.cs` file of `root`, parsed, in the order of the Python walk.
read_files :: proc(root: string) -> [dynamic]File {
	out: [dynamic]File
	for f in core.walk_source_files(root, {".cs"}, SKIP_DIRS) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		p := parse(string(data))
		append(&out, File{rel = f.rel, parsed = p, shim = using_has_shim(p.root, p.source)})
	}
	return out
}

@(private)
is_class_like :: proc(t: string) -> bool {return core.contains_str(CLASS_LIKE, t)}

parse_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("csharp")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	for f in read_files(project.root_path) {
		src := f.parsed.source
		file_scoped := ""
		for child in core.named_children(f.parsed.root) {
			switch type_of(child) {
			case "namespace_declaration":
				visit_namespace(child, "", project, &index, src, f.rel, f.shim)
			case "file_scoped_namespace_declaration":
				name := core.field(child, "name")
				file_scoped = "anon" if core.node_is_null(name) else text(name, src)
				core.ensure_package(project, file_scoped, &index)
			case:
				if is_class_like(type_of(child)) {
					ingest_class(child, file_scoped if file_scoped != "" else "__root__", project, &index, src, f.rel, f.shim)
				}
			}
		}
		for tag in core.find_tags(src, "//") {
			if tag.self_closed do continue
			if tag.kind == "uml-activity" {
				if act := build_activity(tag, f.parsed.root, src, f.rel); act != nil do append(&project.activities, act)
			} else if tag.kind == "uml-sequence" {
				if seq := build_sequence(tag, f.parsed.root, src, f.rel); seq != nil do append(&project.sequences, seq)
			}
		}
	}
	return project, ""
}

@(private)
visit_namespace :: proc(node: Node, parent_qn: string, project: ^core.Project, index: ^map[string]^core.Package, src, file: string, shim: bool) {
	name_node := core.field(node, "name")
	name := "anon" if core.node_is_null(name_node) else text(name_node, src)
	qn := name if parent_qn == "" else fmt.aprintf("%s.%s", parent_qn, name)
	core.ensure_package(project, qn, index)
	body := core.field(node, "body")
	if core.node_is_null(body) do return
	for child in core.named_children(body) {
		if type_of(child) == "namespace_declaration" {
			visit_namespace(child, qn, project, index, src, file, shim)
		} else if is_class_like(type_of(child)) {
			ingest_class(child, qn, project, index, src, file, shim)
		}
	}
}

@(private)
ingest_class :: proc(node: Node, package_qn: string, project: ^core.Project, index: ^map[string]^core.Package, src, file: string, shim: bool) {
	name_node := core.field(node, "name")
	if core.node_is_null(name_node) do return
	name := text(name_node, src)
	cls := core.new_class(name, core.qualify(package_qn, name), kind_for(node, src))
	cls.bases = bases(node, src)
	cls.modifiers = modifiers(node, src)
	cls.location = core.Source_Location{file = file, start_line = core.start_line(node), end_line = core.end_line(node)}
	cls.description = xml_doc_for(node, src)
	cls.rules = extract_rules(node, src, shim)
	body := core.field(node, "body")
	if !core.node_is_null(body) {
		for member in core.named_children(body) do ingest_member(member, cls, src, shim)
	}
	cls.dependencies = core.dedupe(cls.dependencies[:], cls.name)
	pkg := core.ensure_package(project, package_qn, index)
	append(&pkg.classes, cls)
}

@(private)
kind_for :: proc(node: Node, src: string) -> string {
	switch type_of(node) {
	case "interface_declaration":
		return "interface"
	case "struct_declaration":
		return "struct"
	case "record_declaration", "record_struct_declaration":
		return "record"
	case "enum_declaration":
		return "enum"
	}
	mods := modifiers(node, src)
	if core.contains_str(mods[:], "static") do return "static"
	if core.contains_str(mods[:], "abstract") do return "abstract"
	return "class"
}

modifiers :: proc(node: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	for c in core.children(node) do if type_of(c) == "modifier" do append(&out, text(c, src))
	return out
}

@(private)
bases :: proc(node: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	base_list, ok := core.child_of_type(node, "base_list")
	if !ok do return out
	for c in core.named_children(base_list) do append(&out, text(c, src))
	return out
}

// PascalCase identifiers in the `body` of a member, in stack-walk order.
@(private)
body_type_refs :: proc(node: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	body := core.field(node, "body")
	if core.node_is_null(body) do return out
	for n in core.stack_walk({body}) {
		if type_of(n) != "identifier" do continue
		t := text(n, src)
		if t != "" && !core.contains_str(out[:], t) && core.is_pascal_ident(t) do append(&out, t)
	}
	return out
}

@(private)
ingest_member :: proc(node: Node, cls: ^core.Class, src: string, shim: bool) {
	switch type_of(node) {
	case "field_declaration":
		for a in attributes_from_field(node, src) do append(&cls.attributes, a)
	case "property_declaration":
		name := core.field(node, "name")
		type := core.field(node, "type")
		mods := modifiers(node, src)
		append(&cls.attributes, core.Attribute{name = text(name, src), type = text(type, src), visibility = visibility_from(mods[:]), is_static = core.contains_str(mods[:], "static"), is_readonly = core.contains_str(mods[:], "readonly")})
	case "method_declaration", "constructor_declaration":
		append(&cls.operations, operation_from_method(node, src, shim))
		for d in body_type_refs(node, src) do append(&cls.dependencies, d)
	case "enum_member_declaration":
		name := core.field(node, "name")
		if !core.node_is_null(name) {
			append(&cls.attributes, core.Attribute{name = text(name, src), type = cls.name, visibility = .Public, is_static = true})
		}
	}
}

// The type is on the inner `variable_declaration`, not on the field.
@(private)
attributes_from_field :: proc(node: Node, src: string) -> [dynamic]core.Attribute {
	out: [dynamic]core.Attribute
	mods := modifiers(node, src)
	vis := visibility_from(mods[:])
	is_static := core.contains_str(mods[:], "static")
	is_readonly := core.contains_str(mods[:], "readonly") || core.contains_str(mods[:], "const")
	decl, ok := core.named_child_of_type(node, "variable_declaration")
	if !ok do return out
	type_text := text(core.field(decl, "type"), src)
	for d in core.named_children(decl) {
		if type_of(d) != "variable_declarator" do continue
		name := core.field(d, "name")
		if core.node_is_null(name) do continue
		append(&out, core.Attribute{name = text(name, src), type = type_text, visibility = vis, is_static = is_static, is_readonly = is_readonly})
	}
	return out
}

@(private)
operation_from_method :: proc(node: Node, src: string, shim: bool) -> core.Operation {
	mods := modifiers(node, src)
	name_node := core.field(node, "name")
	ret := core.field(node, "returns")
	if core.node_is_null(ret) do ret = core.field(node, "type")
	op := core.Operation {
		name        = "<ctor>" if core.node_is_null(name_node) else text(name_node, src),
		return_type = text(ret, src),
		visibility  = visibility_from(mods[:]),
		is_static   = core.contains_str(mods[:], "static"),
		is_abstract = core.contains_str(mods[:], "abstract"),
		description = xml_doc_for(node, src),
		rules       = extract_rules(node, src, shim),
	}
	params := core.field(node, "parameters")
	if !core.node_is_null(params) {
		for p in core.named_children(params) {
			if type_of(p) != "parameter" do continue
			append(&op.parameters, core.Parameter{name = text(core.field(p, "name"), src), type = text(core.field(p, "type"), src)})
		}
	}
	return op
}

@(private)
visibility_from :: proc(mods: []string) -> core.Visibility {
	if core.contains_str(mods, "private") do return .Private
	if core.contains_str(mods, "protected") do return .Protected
	if core.contains_str(mods, "internal") do return .Package
	if core.contains_str(mods, "public") do return .Public
	return .Private // the C# default for class members
}

// The `///` XML-doc block above a declaration: the text of `<summary>`, or
// the tag-stripped block.
@(private)
xml_doc_for :: proc(node: Node, src: string) -> Maybe(string) {
	lines: [dynamic]string
	sib := core.prev_sibling(node)
	for !core.node_is_null(sib) && type_of(sib) == "comment" {
		raw := strings.trim_space(text(sib, src))
		if !strings.has_prefix(raw, "///") do break
		inject_at(&lines, 0, strings.trim_prefix(raw[3:], " "))
		sib = core.prev_sibling(sib)
	}
	if len(lines) == 0 do return nil
	joined := strings.trim_space(strings.join(lines[:], "\n"))
	if joined == "" do return nil
	if open := find_summary_open(joined); open >= 0 {
		if close := strings.index(joined[open:], "</summary>"); close >= 0 {
			s := core.collapse_ws(strip_tags(joined[open:open + close]))
			if s == "" do return nil
			return s
		}
	}
	s := core.collapse_ws(strip_tags(joined))
	if s == "" do return nil
	return s
}

// The offset after `<summary ...>`, or -1.
@(private)
find_summary_open :: proc(s: string) -> int {
	from := 0
	for {
		i := strings.index(s[from:], "<summary")
		if i < 0 do return -1
		at := from + i + len("<summary")
		if at < len(s) && !is_word_byte(s[at]) {
			close := strings.index_byte(s[at:], '>')
			if close >= 0 do return at + close + 1
		}
		from = at
	}
}

@(private)
is_word_byte :: proc(c: byte) -> bool {
	return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_'
}

// `re.sub(r"<[^>]+>", "", s)`
@(private)
strip_tags :: proc(s: string) -> string {
	b := strings.builder_make()
	i := 0
	for i < len(s) {
		if s[i] == '<' {
			end := strings.index_byte(s[i + 1:], '>')
			if end > 0 {
				i += end + 2
				continue
			}
		}
		strings.write_byte(&b, s[i])
		i += 1
	}
	return strings.to_string(b)
}

// ---------- rule tags ----------

// Does the file import the shim namespace?
using_has_shim :: proc(root: Node, src: string) -> bool {
	for n in core.stack_walk({root}) {
		if type_of(n) == "using_directive" && strings.contains(text(n, src), core.CSHARP_SHIM_NAMESPACE) do return true
	}
	return false
}

extract_rules :: proc(decl: Node, src: string, shim: bool) -> [dynamic]core.Rule_Annotation {
	out: [dynamic]core.Rule_Annotation
	for child in core.children(decl) {
		if type_of(child) != "attribute_list" do continue
		for attr in core.named_children(child) {
			if type_of(attr) != "attribute" do continue
			spec := rule_spec_of(attr, src, shim)
			if spec == nil do continue
			r := core.Rule_Annotation{name = spec.id}
			attr_args(attr, src, &r)
			append(&out, r)
		}
	}
	return out
}

// The catalog entry an `attribute` node names, honouring the shim gate.
rule_spec_of :: proc(attr: Node, src: string, shim: bool) -> ^core.Rule_Spec {
	raw := text(core.field(attr, "name"), src)
	if raw == "" do return nil
	if !(shim || strings.has_prefix(raw, core.CSHARP_SHIM_NAMESPACE + ".")) do return nil
	return core.spec_by_csharp_name(core.last_segment(raw))
}

@(private)
attr_args :: proc(attr: Node, src: string, r: ^core.Rule_Annotation) {
	arglist, ok := core.child_of_type(attr, "attribute_argument_list")
	if !ok do return
	for a in core.children(arglist) {
		if type_of(a) != "attribute_argument" do continue
		kids := core.children(a)
		sep := -1
		for k, i in kids {
			if t := type_of(k); t == "=" || t == ":" {
				sep = i
				break
			}
		}
		if sep >= 1 && type_of(kids[sep - 1]) == "identifier" {
			value := ""
			for k in kids[sep + 1:] {
				if core.is_named(k) {
					value = text(k, src)
					break
				}
			}
			core.str_map_set(&r.kwargs, text(kids[sep - 1], src), value)
		} else {
			value := ""
			for k in kids {
				if core.is_named(k) {
					value = text(k, src)
					break
				}
			}
			append(&r.args, value)
		}
	}
}
