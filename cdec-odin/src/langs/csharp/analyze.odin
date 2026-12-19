package lang_csharp

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"

CTOR_RULE :: "no-instantiation"
FACTORY_RULE :: "factory"
IMMUTABLE_RULE :: "immutable"

// ---------- conformance (Engine B) ----------

// Body analysis for no-instantiation, factory and immutable. Construction is
// precise here: `object_creation_expression` / `array_creation_expression`.
analyze :: proc(root: string, project: ^core.Project) -> [dynamic]core.Finding {
	project_classes: map[string]bool
	for c in core.iter_classes(project) do project_classes[c.name] = true
	factory := factory_index(project)
	findings: [dynamic]core.Finding
	for f in read_files(root) {
		for entry in iter_classes(f.parsed.root, f.parsed.source) {
			analyze_class(entry, f.rel, f.parsed.source, f.shim, &project_classes, &factory, &findings)
		}
	}
	return findings
}

@(private = "file")
Class_Entry :: struct {
	node:  Node,
	qn:    string,
	short: string,
}

@(private = "file")
CONFORMANCE_CLASS_LIKE :: []string{"class_declaration", "interface_declaration", "struct_declaration", "record_declaration", "record_struct_declaration"}

@(private = "file")
iter_classes :: proc(root: Node, src: string) -> [dynamic]Class_Entry {
	out: [dynamic]Class_Entry
	file_scoped := ""
	for child in core.named_children(root) {
		t := type_of(child)
		if t == "namespace_declaration" {
			collect_ns(child, "", src, &out)
		} else if t == "file_scoped_namespace_declaration" {
			name := core.field(child, "name")
			file_scoped = "anon" if core.node_is_null(name) else text(name, src)
		} else if core.contains_str(CONFORMANCE_CLASS_LIKE, t) {
			collect_class(child, file_scoped, src, &out)
		}
	}
	return out
}

@(private = "file")
collect_ns :: proc(node: Node, parent_qn: string, src: string, out: ^[dynamic]Class_Entry) {
	name_node := core.field(node, "name")
	name := "anon" if core.node_is_null(name_node) else text(name_node, src)
	qn := name if parent_qn == "" else fmt.aprintf("%s.%s", parent_qn, name)
	body := core.field(node, "body")
	if core.node_is_null(body) do return
	for child in core.named_children(body) {
		t := type_of(child)
		if t == "namespace_declaration" do collect_ns(child, qn, src, out)
		else if core.contains_str(CONFORMANCE_CLASS_LIKE, t) do collect_class(child, qn, src, out)
	}
}

@(private = "file")
collect_class :: proc(node: Node, package_qn: string, src: string, out: ^[dynamic]Class_Entry) {
	name_node := core.field(node, "name")
	if core.node_is_null(name_node) do return
	name := text(name_node, src)
	qn := name if package_qn == "" else fmt.aprintf("%s.%s", package_qn, name)
	append(out, Class_Entry{node = node, qn = qn, short = name})
}

@(private = "file")
find_rule :: proc(rules: []core.Rule_Annotation, name: string) -> (core.Rule_Annotation, bool) {
	// `{r.name: r}`: the last tag of a name wins.
	found: core.Rule_Annotation
	ok := false
	for r in rules do if r.name == name {found = r;ok = true}
	return found, ok
}

@(private = "file")
analyze_class :: proc(e: Class_Entry, file, src: string, shim: bool, project_classes: ^map[string]bool, factory: ^map[string][dynamic]string, out: ^[dynamic]core.Finding) {
	crules := extract_rules(e.node, src, shim)
	class_noinst: Maybe([dynamic]string)
	if r, ok := find_rule(crules[:], CTOR_RULE); ok do class_noinst = str_list(get_kwarg(r.kwargs, "allow"))
	_, is_immutable := find_rule(crules[:], IMMUTABLE_RULE)
	fields := field_names(e.node, src)
	body := core.field(e.node, "body")
	if core.node_is_null(body) do return
	for member in core.named_children(body) {
		mt := type_of(member)
		if mt != "method_declaration" && mt != "constructor_declaration" do continue
		is_ctor := mt == "constructor_declaration"
		mrules := extract_rules(member, src, shim)
		noinst := class_noinst
		if r, ok := find_rule(mrules[:], CTOR_RULE); ok do noinst = str_list(get_kwarg(r.kwargs, "allow"))
		name_node := core.field(member, "name")
		name := "<ctor>" if core.node_is_null(name_node) else text(name_node, src)
		body_nodes := method_body_nodes(member)
		for c in constructions(body_nodes[:], src) {
			is_construction := c.name in project_classes || core.first_is_upper(c.name)
			if allow, has := noinst.?; has && is_construction && !core.contains_str(allow[:], c.name) {
				append(out, core.Finding{rule = CTOR_RULE, qualified_name = e.qn, message = fmt.aprintf("'%s.%s' is tagged [NoInstantiation] but constructs '%s'.", e.qn, name, c.name), detail = fmt.aprintf("%s->%s", name, c.name), file = file, line = c.line})
			}
			if designated, has := factory[c.name]; has && !core.contains_str(designated[:], e.short) {
				append(out, core.Finding{rule = FACTORY_RULE, qualified_name = e.qn, message = fmt.aprintf("'%s.%s' constructs '%s' outside its designated factory (%s).", e.qn, name, c.name, allowed_text(designated[:])), detail = fmt.aprintf("%s->%s", name, c.name), file = file, line = c.line})
			}
		}
		if is_immutable && !is_ctor {
			for a in field_assignments(body_nodes[:], fields[:], src) {
				append(out, core.Finding{rule = IMMUTABLE_RULE, qualified_name = e.qn, message = fmt.aprintf("'%s' is [Immutable] but '%s' reassigns field '%s' outside the constructor.", e.qn, name, a.name), detail = fmt.aprintf("%s.%s", name, a.name), file = file, line = a.line})
			}
		}
	}
}

allowed_text :: proc(designated: []string) -> string {
	s := core.sorted_strings(designated)
	if len(s) == 0 do return "(none)"
	return strings.join(s[:], ", ")
}

// Created type name -> the class names designated to construct it.
@(private = "file")
factory_index :: proc(project: ^core.Project) -> map[string][dynamic]string {
	idx: map[string][dynamic]string
	for c in core.iter_classes(project) {
		sources: [dynamic]core.Rule_Annotation
		for r in c.rules do append(&sources, r)
		for op in c.operations do for r in op.rules do append(&sources, r)
		for r in sources {
			if r.name != FACTORY_RULE do continue
			for created in str_list(get_kwarg(r.kwargs, "creates")) {
				list := idx[created]
				if !core.contains_str(list[:], c.name) do append(&list, c.name)
				idx[created] = list
			}
		}
	}
	return idx
}

// Case-insensitive kwarg lookup (C# writes `Allow` / `Creates`).
@(private = "file")
get_kwarg :: proc(kwargs: core.Str_Map, name: string) -> string {
	for k, i in kwargs.keys {
		if strings.to_lower(k, context.temp_allocator) == strings.to_lower(name, context.temp_allocator) do return kwargs.values[i]
	}
	return ""
}

// The quoted strings of a C# array literal: `new[] { "List" }` -> {List}.
@(private = "file")
str_list :: proc(text_: string) -> [dynamic]string {
	out: [dynamic]string
	i := 0
	for i < len(text_) {
		if text_[i] != '"' {
			i += 1
			continue
		}
		end := strings.index_byte(text_[i + 1:], '"')
		if end < 0 do break
		s := text_[i + 1:i + 1 + end]
		if !core.contains_str(out[:], s) do append(&out, s)
		i += end + 2
	}
	return out
}

// The block and/or arrow body of a method, never its attributes.
@(private = "file")
method_body_nodes :: proc(method: Node) -> [dynamic]Node {
	out: [dynamic]Node
	block := core.field(method, "body")
	if !core.node_is_null(block) do append(&out, block)
	for c in core.children(method) {
		if type_of(c) == "arrow_expression_clause" && !(len(out) > 0 && core.same_node(out[0], c)) do append(&out, c)
	}
	return out
}

@(private = "file")
Named_Line :: struct {
	name: string,
	line: int,
}

@(private = "file")
constructions :: proc(body: []Node, src: string) -> [dynamic]Named_Line {
	out: [dynamic]Named_Line
	for n in core.stack_walk(body) {
		t := type_of(n)
		if t != "object_creation_expression" && t != "array_creation_expression" do continue
		type_node := core.field(n, "type")
		if core.node_is_null(type_node) do continue
		name := text(type_node, src)
		if lt := strings.index_byte(name, '<'); lt >= 0 do name = name[:lt]
		name = strings.trim_space(core.last_segment(name))
		if name != "" do append(&out, Named_Line{name, core.start_line(n)})
	}
	return out
}

// `A = x` in `new T { A = x }`, also nested: `A` is a member of the new object.
// In an array initializer, `{ a = x }` is a real assignment.
@(private = "file")
is_member_init :: proc(n: core.Node) -> bool {
	holder := core.node_parent(n)
	if core.node_is_null(holder) || type_of(holder) != "initializer_expression" do return false
	owner := core.node_parent(holder)
	if core.node_is_null(owner) do return false
	switch type_of(owner) {
	case "object_creation_expression", "implicit_object_creation_expression", "assignment_expression":
		return true
	}
	return false
}

@(private = "file")
field_assignments :: proc(body: []Node, fields: []string, src: string) -> [dynamic]Named_Line {
	out: [dynamic]Named_Line
	for n in core.stack_walk(body) {
		if type_of(n) != "assignment_expression" || is_member_init(n) do continue
		left := core.field(n, "left")
		if core.node_is_null(left) do continue
		switch type_of(left) {
		case "member_access_expression":
			obj := core.field(left, "expression")
			name := core.field(left, "name")
			if !core.node_is_null(obj) && type_of(obj) == "this" && !core.node_is_null(name) {
				append(&out, Named_Line{text(name, src), core.start_line(n)})
			}
		case "identifier":
			t := text(left, src)
			if core.contains_str(fields, t) do append(&out, Named_Line{t, core.start_line(n)})
		}
	}
	return out
}

@(private = "file")
field_names :: proc(cls: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	body := core.field(cls, "body")
	if core.node_is_null(body) do return out
	for m in core.named_children(body) {
		switch type_of(m) {
		case "field_declaration":
			decl, ok := core.named_child_of_type(m, "variable_declaration")
			if !ok do continue
			for d in core.named_children(decl) {
				if type_of(d) != "variable_declarator" do continue
				nn := core.field(d, "name")
				if !core.node_is_null(nn) do append(&out, text(nn, src))
			}
		case "property_declaration":
			nn := core.field(m, "name")
			if !core.node_is_null(nn) do append(&out, text(nn, src))
		}
	}
	return out
}

// ---------- fingerprints (Engine C) ----------

DIGEST_ALGO :: "cs-ts/1"

@(private = "file")
MEMBER_LIKE :: []string{"method_declaration", "constructor_declaration", "destructor_declaration", "property_declaration", "operator_declaration", "indexer_declaration"}

@(private = "file")
Fp_Ctx :: struct {
	shim:               bool,
	include_docstrings: bool,
}

collect_lockables :: proc(root: string, include_docstrings: bool) -> [dynamic]core.Lock_Target {
	out: [dynamic]core.Lock_Target
	for f in read_files(core.absolute_path(root)) {
		ctx := Fp_Ctx{shim = f.shim, include_docstrings = include_docstrings}
		src := f.parsed.source
		file_scoped := ""
		for child in core.named_children(f.parsed.root) {
			t := type_of(child)
			if t == "namespace_declaration" {
				fp_namespace(child, "", src, f.rel, &ctx, &out)
			} else if t == "file_scoped_namespace_declaration" {
				name := core.field(child, "name")
				file_scoped = "anon" if core.node_is_null(name) else text(name, src)
			} else if core.contains_str(CLASS_LIKE, t) {
				fp_class(child, file_scoped, src, f.rel, &ctx, &out)
			}
		}
	}
	return out
}

@(private = "file")
fp_namespace :: proc(node: Node, parent_qn, src, file: string, ctx: ^Fp_Ctx, out: ^[dynamic]core.Lock_Target) {
	name_node := core.field(node, "name")
	name := "anon" if core.node_is_null(name_node) else text(name_node, src)
	qn := name if parent_qn == "" else fmt.aprintf("%s.%s", parent_qn, name)
	body := core.field(node, "body")
	if core.node_is_null(body) do return
	for child in core.named_children(body) {
		t := type_of(child)
		if t == "namespace_declaration" do fp_namespace(child, qn, src, file, ctx, out)
		else if core.contains_str(CLASS_LIKE, t) do fp_class(child, qn, src, file, ctx, out)
	}
}

@(private = "file")
fp_class :: proc(node: Node, package_qn, src, file: string, ctx: ^Fp_Ctx, out: ^[dynamic]core.Lock_Target) {
	name_node := core.field(node, "name")
	if core.node_is_null(name_node) do return
	name := text(name_node, src)
	target := name if package_qn == "" else fmt.aprintf("%s.%s", package_qn, name)
	emit({node}, target, "class", src, file, ctx, out)
	body := core.field(node, "body")
	if core.node_is_null(body) do return
	group_names: [dynamic]string
	groups: map[string][dynamic]Node
	for member in core.named_children(body) {
		t := type_of(member)
		if core.contains_str(CLASS_LIKE, t) {
			fp_class(member, target, src, file, ctx, out)
		} else if core.contains_str(MEMBER_LIKE, t) {
			mname := member_name(member, src)
			if mname == "" do continue
			if mname not_in groups do append(&group_names, mname)
			list := groups[mname]
			append(&list, member)
			groups[mname] = list
		}
	}
	for mname in group_names {
		emit(groups[mname][:], fmt.aprintf("%s.%s", target, mname), "method", src, file, ctx, out)
	}
}

@(private = "file")
emit :: proc(group: []Node, target, kind, src, file: string, ctx: ^Fp_Ctx, out: ^[dynamic]core.Lock_Target) {
	digests: [dynamic]string
	for n in group do append(&digests, core.sha256_hex(core.ts_canonical(n, src, drop, ctx, empty_space = true)))
	slice.sort(digests[:])
	digest := digests[0] if len(digests) == 1 else core.sha256_hex(strings.concatenate({"group:", strings.join(digests[:], "|")}))
	t := core.Lock_Target{target = target, kind = kind, digest = digest, algo = DIGEST_ALGO, file = file, line = core.start_line(group[0])}
	for n in group {
		rules := extract_rules(n, src, ctx.shim)
		core.merge_lock_params(&t.params, &t.declared, rules[:])
	}
	append(out, t)
}

@(private = "file")
drop :: proc(n: Node, src: string, data: rawptr) -> bool {
	ctx := cast(^Fp_Ctx)data
	switch type_of(n) {
	case "comment":
		return !ctx.include_docstrings
	case "attribute":
		return is_lock_attribute(n, src, ctx.shim)
	case "attribute_list":
		// Dropping `[Locked]` must not leave an empty `[]` behind.
		for c in core.named_children(n) {
			if type_of(c) == "attribute" && !is_lock_attribute(c, src, ctx.shim) do return false
		}
		return true
	}
	return false
}

@(private = "file")
is_lock_attribute :: proc(attr: Node, src: string, shim: bool) -> bool {
	spec := rule_spec_of(attr, src, shim)
	return spec != nil && spec.id == core.LOCK_RULE
}

@(private = "file")
member_name :: proc(node: Node, src: string) -> string {
	name := core.field(node, "name")
	if !core.node_is_null(name) do return text(name, src)
	switch type_of(node) {
	case "constructor_declaration":
		return ".ctor"
	case "destructor_declaration":
		return ".dtor"
	case "indexer_declaration":
		return "this[]"
	}
	return ""
}
