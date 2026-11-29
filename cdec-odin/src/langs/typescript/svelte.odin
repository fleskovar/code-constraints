// Svelte 5 (`svelte/parser.py`): each `.svelte` file is one component class.
// Its `<script>` blocks are parsed as TypeScript; component tags in the markup
// become attributes typed with the imported component.
package lang_typescript

import "core:fmt"
import "core:strings"
import "cdec:core"
import ts_ts "deps:odin-tree-sitter/parsers/typescript"

parse_svelte_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("svelte")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	// Plain .ts files first, with the TypeScript grammar (also for .tsx).
	for f in ts_files(project.root_path) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		p := core.parse_with(ts_ts.tree_sitter_typescript(), string(data))
		pkg := core.package_from_rel(f.rel)
		core.ensure_package(project, pkg, &index)
		ctx := Ctx{project, &index, p.source, f.rel}
		for child in core.named_children(p.root) do visit_top_level(child, pkg, &ctx)
	}
	for f in core.walk_source_files(project.root_path, {".svelte"}, SKIP_DIRS) {
		parse_svelte_file(f, project.root_path, project, &index)
	}
	return project, ""
}

@(private = "file")
Script :: struct {
	attrs: string,
	body:  string,
}

// `<script\b([^>]*)>(.*?)</script\s*>`, case-insensitive.
@(private = "file")
find_scripts :: proc(s: string) -> [dynamic]Script {
	out: [dynamic]Script
	lower := strings.to_lower(s)
	i := 0
	for {
		at := strings.index(lower[i:], "<script")
		if at < 0 do break
		at += i
		after := at + len("<script")
		if after < len(s) && is_word(s[after]) {
			i = after
			continue
		}
		gt := strings.index_byte(s[after:], '>')
		if gt < 0 do break
		body_start := after + gt + 1
		close := find_close(lower, body_start, "</script")
		if close.start < 0 do break
		append(&out, Script{attrs = s[after:after + gt], body = s[body_start:close.start]})
		i = close.end
	}
	return out
}

@(private = "file")
Span :: struct {
	start, end: int,
}

// The next `</tag\s*>` at or after `from` in lowercased text.
@(private = "file")
find_close :: proc(lower: string, from: int, tag: string) -> Span {
	i := from
	for {
		at := strings.index(lower[i:], tag)
		if at < 0 do return Span{-1, -1}
		at += i
		j := at + len(tag)
		for j < len(lower) && strings.is_space(rune(lower[j])) do j += 1
		if j < len(lower) && lower[j] == '>' do return Span{at, j + 1}
		i = at + 1
	}
}

// Remove `<style ...>...</style>` blocks or `<!--...-->` comments.
@(private = "file")
remove_blocks :: proc(s: string, open, close_tag: string, is_tag: bool) -> string {
	b := strings.builder_make()
	lower := strings.to_lower(s)
	i := 0
	for i < len(s) {
		at := strings.index(lower[i:], open)
		if at < 0 do break
		at += i
		if is_tag {
			after := at + len(open)
			if after < len(s) && is_word(s[after]) {
				strings.write_string(&b, s[i:after])
				i = after
				continue
			}
			gt := strings.index_byte(s[after:], '>')
			if gt < 0 do break
			end := find_close(lower, after + gt + 1, close_tag)
			if end.start < 0 do break
			strings.write_string(&b, s[i:at])
			i = end.end
		} else {
			end := strings.index(s[at + len(open):], close_tag)
			if end < 0 do break
			strings.write_string(&b, s[i:at])
			i = at + len(open) + end + len(close_tag)
		}
	}
	strings.write_string(&b, s[i:])
	return strings.to_string(b)
}

@(private = "file")
remove_scripts :: proc(s: string) -> string {
	return remove_blocks(s, "<script", "</script", true)
}

@(private = "file")
is_word :: proc(c: byte) -> bool {
	return (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_'
}

@(private = "file")
component_name :: proc(abs: string) -> string {
	stem := core.path_stem(core.to_slash(abs))
	switch strings.to_lower(stem) {
	case "index", "+page", "+layout":
		// `file.parent.name`: the folder, the project root included.
		parent := core.last_segment(core.to_slash(core.parent_dir(abs)), '/')
		return parent if parent != "" else stem
	}
	return stem
}

@(private = "file")
parse_svelte_file :: proc(f: core.Source_File, root: string, project: ^core.Project, index: ^map[string]^core.Package) {
	pkg_qn := core.package_from_rel(f.rel)
	pkg := core.ensure_package(project, pkg_qn, index)
	text_, ok := core.read_text(f.abs)
	if !ok do return
	name := component_name(f.abs)
	component := core.new_class(name, core.qualify(pkg_qn, name), "class")
	n_lines := len(strings.split_lines(strings.trim_suffix(text_, "\n")))
	if text_ == "" do n_lines = 1
	component.location = core.Source_Location{file = f.rel, start_line = 1, end_line = max(n_lines, 1)}
	markup := remove_blocks(text_, "<style", "</style", true)
	markup = remove_blocks(markup, "<!--", "-->", false)
	imports: core.Str_Map
	for script in find_scripts(markup) {
		p := core.parse_with(ts_ts.tree_sitter_typescript(), script.body)
		ingest_script(p.root, p.source, component, pkg_qn, project, index, &imports, f.rel)
	}
	markup_only := remove_scripts(markup)
	referenced: [dynamic]string
	for tag in component_tags(markup_only) {
		head := tag
		if dot := strings.index_byte(tag, '.'); dot >= 0 do head = tag[:dot]
		if _, imported := core.str_map_get(imports, head); !imported do continue
		if core.contains_str(referenced[:], tag) do continue
		append(&referenced, tag)
	}
	for ref in referenced {
		head := ref
		if dot := strings.index_byte(ref, '.'); dot >= 0 do head = ref[:dot]
		module, _ := core.str_map_get(imports, head)
		append(&component.attributes, core.Attribute{name = attr_name_for_ref(ref), type = resolve_component_qn(module, f, root, ref), visibility = .Private})
	}
	append(&pkg.classes, component)
}

// `<([A-Z][A-Za-z0-9_$.]*)\b`
@(private = "file")
component_tags :: proc(s: string) -> [dynamic]string {
	out: [dynamic]string
	for i in 0 ..< len(s) {
		if s[i] != '<' || i + 1 >= len(s) || !(s[i + 1] >= 'A' && s[i + 1] <= 'Z') do continue
		j := i + 2
		for j < len(s) && (is_word(s[j]) || s[j] == '$' || s[j] == '.') do j += 1
		// `\b` after the name: backtrack over a trailing `.` or `$`.
		for j > i + 2 && !is_word(s[j - 1]) && (j >= len(s) || !is_word(s[j])) do j -= 1
		append(&out, s[i + 1:j])
	}
	return out
}

@(private = "file")
attr_name_for_ref :: proc(ref: string) -> string {
	safe, _ := strings.replace_all(ref, ".", "_")
	if safe == "" do return "_ref"
	return fmt.aprintf("_%s%s", strings.to_lower(safe[:1]), safe[1:])
}

@(private = "file")
resolve_component_qn :: proc(module: string, importer: core.Source_File, root: string, ref: string) -> string {
	short := core.last_segment(ref)
	if !strings.has_prefix(module, ".") && !strings.has_prefix(module, "/") do return short
	target := core.absolute_path(core.join_path(core.parent_dir(importer.abs), module))
	with_suffix :: proc(p, suffix: string) -> string {
		dir := core.parent_dir(p)
		name := core.last_segment(core.to_slash(p), '/')
		dot := strings.last_index_byte(name, '.')
		if dot > 0 do name = name[:dot]
		return core.join_path(dir, strings.concatenate({name, suffix}))
	}
	candidates := []string{target, with_suffix(target, ".svelte"), with_suffix(target, ".ts"), with_suffix(target, ".tsx"), core.join_path(target, strings.concatenate({short, ".svelte"})), core.join_path(target, "index.svelte"), core.join_path(target, "index.ts")}
	root_slash := strings.concatenate({strings.trim_suffix(core.to_slash(root), "/"), "/"})
	for c in candidates {
		if !core.is_file(c) do continue
		cs := core.to_slash(c)
		if !strings.has_prefix(strings.to_lower(cs), strings.to_lower(root_slash)) do continue
		rel := cs[len(root_slash):]
		pkg := core.package_from_rel(rel)
		if strings.has_suffix(rel, ".svelte") do return core.qualify(pkg, component_name(c))
		return core.qualify(pkg, short)
	}
	return short
}

@(private = "file")
ingest_script :: proc(root: Node, src: string, component: ^core.Class, pkg: string, project: ^core.Project, index: ^map[string]^core.Package, imports: ^core.Str_Map, file: string) {
	for node in core.named_children(root) {
		n := node
		if type_of(node) == "export_statement" && core.named_child_count(node) == 1 do n = core.named_child(node, 0)
		switch type_of(n) {
		case "import_statement":
			record_import(n, src, imports)
		case "lexical_declaration":
			for a in attributes_from_lexical(n, src) {
				dup := false
				for x in component.attributes do if x.name == a.name do dup = true
				if !dup do append(&component.attributes, a)
			}
		case "function_declaration":
			append(&component.operations, operation_from_function(n, src))
		case "class_declaration", "abstract_class_declaration", "interface_declaration", "enum_declaration", "type_alias_declaration", "internal_module":
			ctx := Ctx{project, index, src, file}
			visit_top_level(n, pkg, &ctx)
		}
	}
}

@(private = "file")
record_import :: proc(node: Node, src: string, imports: ^core.Str_Map) {
	module_node, ok := core.named_child_of_type(node, "string")
	if !ok do return
	module := string_value(module_node, src)
	clause, has_clause := core.named_child_of_type(node, "import_clause")
	if !has_clause do return
	for child in core.named_children(clause) {
		switch type_of(child) {
		case "identifier":
			core.str_map_set(imports, text(child, src), module)
		case "namespace_import":
			for c in core.named_children(child) do if type_of(c) == "identifier" do core.str_map_set(imports, text(c, src), module)
		case "named_imports":
			for spec in core.named_children(child) {
				if type_of(spec) != "import_specifier" do continue
				last := ""
				for c in core.named_children(spec) do if type_of(c) == "identifier" do last = text(c, src)
				if last != "" do core.str_map_set(imports, last, module)
			}
		}
	}
}

@(private = "file")
string_value :: proc(node: Node, src: string) -> string {
	for c in core.named_children(node) do if type_of(c) == "string_fragment" do return text(c, src)
	raw := text(node, src)
	if len(raw) >= 2 && (raw[0] == '\'' || raw[0] == '"' || raw[0] == '`') do return raw[1:len(raw) - 1]
	return raw
}

RUNE_NAMES :: []string{"$state", "$derived", "$props", "$bindable", "$effect"}

@(private = "file")
attributes_from_lexical :: proc(node: Node, src: string) -> [dynamic]core.Attribute {
	out: [dynamic]core.Attribute
	for decl in core.named_children(node) {
		if type_of(decl) != "variable_declarator" do continue
		name_node := core.field(decl, "name")
		if core.node_is_null(name_node) {
			if core.named_child_count(decl) == 0 do continue
			name_node = core.named_child(decl, 0)
		}
		type_node, has_type := core.named_child_of_type(decl, "type_annotation")
		type_text := strip_type_annotation(text(type_node, src)) if has_type else ""
		// The Python code compares nodes with `is`; a node from
		// `child_by_field_name` is a new object, so only the type annotation
		// is skipped here and the initializer is the last other named child.
		init: Node
		has_init := false
		for c in core.named_children(decl) {
			if has_type && core.same_node(c, type_node) do continue
			init, has_init = c, true
		}
		if t := type_of(name_node); t == "object_pattern" || t == "array_pattern" {
			hint := rune_type_hint(init, has_init, src)
			for sub in flatten_pattern(name_node, src) {
				append(&out, core.Attribute{name = sub, type = hint, visibility = .Public, default = rune_default(init, has_init, src)})
			}
		} else {
			append(&out, core.Attribute{name = text(name_node, src), type = type_text, visibility = .Public, default = rune_default(init, has_init, src)})
		}
	}
	return out
}

@(private = "file")
flatten_pattern :: proc(pattern: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	for child in core.named_children(pattern) {
		switch type_of(child) {
		case "shorthand_property_identifier_pattern", "identifier":
			append(&out, text(child, src))
		case "object_assignment_pattern":
			if core.named_child_count(child) > 0 do append(&out, text(core.named_child(child, 0), src))
		case "pair_pattern":
			for c in core.named_children(child) {
				if t := type_of(c); t == "identifier" || t == "shorthand_property_identifier_pattern" do append(&out, text(c, src))
			}
		case "object_pattern", "array_pattern":
			for s in flatten_pattern(child, src) do append(&out, s)
		}
	}
	return out
}

@(private = "file")
rune_default :: proc(init: Node, has: bool, src: string) -> Maybe(string) {
	if !has do return nil
	t := strings.trim_space(text(init, src))
	if t == "" do return nil
	cut, truncated := core.truncate_runes(t, 60)
	return strings.concatenate({cut, "…"}) if truncated else cut
}

@(private = "file")
rune_type_hint :: proc(init: Node, has: bool, src: string) -> string {
	if !has do return ""
	raw := strings.trim_space(text(init, src))
	for r in RUNE_NAMES do if strings.has_prefix(raw, strings.concatenate({r, "("})) do return r
	return ""
}

@(private = "file")
operation_from_function :: proc(node: Node, src: string) -> core.Operation {
	op := core.Operation{name = text(core.field(node, "name"), src), return_type = annotation_of(node, src), visibility = .Public}
	params := core.field(node, "parameters")
	if !core.node_is_null(params) {
		for p in core.named_children(params) {
			if t := type_of(p); t == "required_parameter" || t == "optional_parameter" do append(&op.parameters, parameter_from(p, src))
		}
	}
	return op
}
