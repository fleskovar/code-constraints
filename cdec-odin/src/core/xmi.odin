// `Project` <-> XMI 2.1 with the private `cdec:` namespace for diff status
// and metadata (`core/xmi_writer.py`, `core/xmi_reader.py`).
//
// The reader matches elements by the prefixes this tool writes (`xmi:`,
// `uml:`, `cdec:`). Like the Python reader it reads only our own documents.
package core

import "core:fmt"
import "core:strconv"
import "core:strings"

NS_XMI :: "http://www.omg.org/spec/XMI/20110701"
NS_UML :: "http://www.omg.org/spec/UML/20110701"
NS_CDEC :: "http://code-constraints/ext/1"
XMI_VERSION :: "2.1"

INFO_ATTRS :: [?]string{"kind", "id", "title", "created", "author", "commit", "branch", "source"}

// ---------- writer ----------

xmi_serialize :: proc(project: ^Project) -> string {
	root := xml_new("xmi:XMI")
	xml_set(root, "xmlns:xmi", NS_XMI)
	xml_set(root, "xmlns:uml", NS_UML)
	xml_set(root, "xmlns:cdec", NS_CDEC)
	xml_set(root, "xmi:version", XMI_VERSION)

	model := xml_sub(root, "uml:Model")
	xml_set(model, "xmi:id", "model-root")
	xml_set(model, "name", "RootModel")
	set_status(model, .Unchanged)
	xml_set(model, "cdec:sourceLanguage", project.source_language)
	if project.root_path != "" do xml_set(model, "cdec:rootPath", project.root_path)
	if project.info != nil do write_info(model, project.info)
	for p in project.packages do write_package(model, p)
	for a in project.activities do write_activity(model, a)
	for s in project.sequences do write_sequence(model, s)
	for a in project.associations do write_association(model, a)
	return xml_serialize(root)
}

@(private = "file")
info_value :: proc(info: ^Model_Info, name: string) -> string {
	switch name {
	case "kind":
		return info.kind
	case "id":
		return info.id
	case "title":
		return info.title
	case "created":
		return info.created
	case "author":
		return info.author
	case "commit":
		return info.commit
	case "branch":
		return info.branch
	case "source":
		return info.source
	}
	return ""
}

@(private = "file")
info_element :: proc(parent: ^Xml_Element, tag: string, info: ^Model_Info) -> ^Xml_Element {
	el := xml_sub(parent, tag)
	for name in INFO_ATTRS {
		if v := info_value(info, name); v != "" do xml_set(el, name, v)
	}
	if info.dirty do xml_set(el, "dirty", "true")
	return el
}

@(private = "file")
write_info :: proc(parent: ^Xml_Element, info: ^Model_Info) {
	el := info_element(parent, "cdec:info", info)
	if info.rationale != "" do xml_sub(el, "cdec:rationale").text = info.rationale
	if info.based_on != nil do info_element(el, "cdec:basedOn", info.based_on)
	for k, i in info.notes.keys {
		note := xml_sub(el, "cdec:note")
		xml_set(note, "element", k)
		note.text = info.notes.values[i]
	}
}

@(private = "file")
set_status :: proc(el: ^Xml_Element, s: Diff_Status) {
	xml_set(el, "cdec:status", DIFF_STATUS_NAMES[s])
}

@(private = "file")
write_association :: proc(parent: ^Xml_Element, a: Association) {
	el := xml_sub(parent, "packagedElement")
	xml_set(el, "xmi:type", "uml:Association")
	if n, ok := a.name.?; ok && n != "" do xml_set(el, "name", n)
	xml_set(el, "cdec:source", a.source)
	xml_set(el, "cdec:target", a.target)
	if v, ok := a.source_multiplicity.?; ok && v != "" do xml_set(el, "cdec:sourceMultiplicity", v)
	if v, ok := a.target_multiplicity.?; ok && v != "" do xml_set(el, "cdec:targetMultiplicity", v)
	if v, ok := a.source_role.?; ok && v != "" do xml_set(el, "cdec:sourceRole", v)
	if v, ok := a.target_role.?; ok && v != "" do xml_set(el, "cdec:targetRole", v)
	set_status(el, a.status)
}

@(private = "file")
write_package :: proc(parent: ^Xml_Element, p: ^Package) {
	el := xml_sub(parent, "packagedElement")
	xml_set(el, "xmi:type", "uml:Package")
	xml_set(el, "xmi:id", package_stable_id(p))
	xml_set(el, "name", p.name)
	xml_set(el, "cdec:qualifiedName", p.qualified_name)
	set_status(el, p.status)
	set_layout(el, p.layout)
	write_comment(el, p.description, fmt.tprintf("Package|%s", p.qualified_name))
	for c in p.classes do write_class(el, c)
	for s in p.sub_packages do write_package(el, s)
}

@(private = "file")
class_xmi_type :: proc(kind: string) -> string {
	switch kind {
	case "interface":
		return "uml:Interface"
	case "enum":
		return "uml:Enumeration"
	}
	return "uml:Class"
}

@(private = "file")
write_class :: proc(parent: ^Xml_Element, c: ^Class) {
	el := xml_sub(parent, "packagedElement")
	xml_set(el, "xmi:type", class_xmi_type(c.kind))
	xml_set(el, "xmi:id", class_stable_id(c))
	xml_set(el, "name", c.name)
	xml_set(el, "cdec:qualifiedName", c.qualified_name)
	xml_set(el, "cdec:kind", c.kind)
	set_status(el, c.status)
	set_layout(el, c.layout)
	if c.kind == "abstract" do xml_set(el, "isAbstract", "true")
	if loc, ok := c.location.?; ok do set_location(el, loc)
	write_comment(el, c.description, fmt.tprintf("Class|%s", c.qualified_name))
	write_rules(el, c.rules[:])
	for base in c.bases {
		gen := xml_sub(el, "generalization")
		xml_set(gen, "xmi:type", "uml:Generalization")
		xml_set(gen, "cdec:general", base)
	}
	for dep in c.dependencies do xml_set(xml_sub(el, "cdec:dependency"), "type", dep)
	for m in c.modifiers do xml_set(xml_sub(el, "cdec:modifier"), "name", m)
	for a in c.attributes do write_attribute(el, a, c.qualified_name)
	for op in c.operations do write_operation(el, op, c.qualified_name)
}

@(private = "file")
set_location :: proc(el: ^Xml_Element, loc: Source_Location) {
	xml_set(el, "cdec:file", loc.file)
	xml_set(el, "cdec:startLine", fmt.aprintf("%d", loc.start_line))
	xml_set(el, "cdec:endLine", fmt.aprintf("%d", loc.end_line))
}

@(private = "file")
write_attribute :: proc(parent: ^Xml_Element, a: Attribute, owner: string) {
	el := xml_sub(parent, "ownedAttribute")
	xml_set(el, "xmi:type", "uml:Property")
	xml_set(el, "name", a.name)
	xml_set(el, "visibility", VISIBILITY_NAMES[a.visibility])
	xml_set(el, "cdec:type", a.type)
	if a.is_static do xml_set(el, "isStatic", "true")
	if a.is_readonly do xml_set(el, "isReadOnly", "true")
	if d, ok := a.default.?; ok do xml_set(el, "cdec:default", d)
	set_status(el, a.status)
	write_comment(el, a.description, fmt.tprintf("Attribute|%s|%s", owner, attribute_signature(a)))
}

@(private = "file")
write_operation :: proc(parent: ^Xml_Element, op: Operation, owner: string) {
	el := xml_sub(parent, "ownedOperation")
	xml_set(el, "xmi:type", "uml:Operation")
	xml_set(el, "name", op.name)
	xml_set(el, "visibility", VISIBILITY_NAMES[op.visibility])
	if op.is_static do xml_set(el, "isStatic", "true")
	if op.is_abstract do xml_set(el, "isAbstract", "true")
	set_status(el, op.status)
	write_comment(el, op.description, fmt.tprintf("Operation|%s|%s", owner, operation_signature(op)))
	write_rules(el, op.rules[:])
	for p in op.parameters do write_parameter(el, p, "in")
	if op.return_type != "" do write_parameter(el, Parameter{name = "return", type = op.return_type}, "return")
}

@(private = "file")
write_parameter :: proc(parent: ^Xml_Element, p: Parameter, direction: string) {
	el := xml_sub(parent, "ownedParameter")
	xml_set(el, "xmi:type", "uml:Parameter")
	xml_set(el, "name", p.name)
	xml_set(el, "direction", direction)
	xml_set(el, "cdec:type", p.type)
	if d, ok := p.default.?; ok do xml_set(el, "cdec:default", d)
}

@(private = "file")
NODE_XMI_TYPES := [?][2]string {
	{"initial", "uml:InitialNode"},
	{"final", "uml:ActivityFinalNode"},
	{"action", "uml:OpaqueAction"},
	{"decision", "uml:DecisionNode"},
	{"merge", "uml:MergeNode"},
	{"fork", "uml:ForkNode"},
	{"join", "uml:JoinNode"},
}

@(private = "file")
write_activity :: proc(parent: ^Xml_Element, act: ^Activity) {
	el := xml_sub(parent, "packagedElement")
	xml_set(el, "xmi:type", "uml:Activity")
	xml_set(el, "xmi:id", activity_stable_id(act))
	xml_set(el, "name", act.name)
	xml_set(el, "cdec:granularity", act.granularity)
	set_status(el, act.status)
	if loc, ok := act.location.?; ok do set_location(el, loc)
	for n in act.nodes {
		ne := xml_sub(el, "node")
		xmi_type := "uml:OpaqueAction"
		for pair in NODE_XMI_TYPES do if pair[0] == n.kind do xmi_type = pair[1]
		xml_set(ne, "xmi:type", xmi_type)
		xml_set(ne, "xmi:id", n.id)
		if n.label != "" do xml_set(ne, "name", n.label)
		set_status(ne, n.status)
		set_layout(ne, n.layout)
	}
	for e in act.edges {
		ee := xml_sub(el, "edge")
		xml_set(ee, "xmi:type", "uml:ControlFlow")
		xml_set(ee, "source", e.source)
		xml_set(ee, "target", e.target)
		if e.guard != "" do xml_set(ee, "cdec:guard", e.guard)
		set_status(ee, e.status)
		if el_, ok := e.edge_layout.?; ok && len(el_.waypoints) > 0 {
			pts: [dynamic]string
			for w in el_.waypoints do append(&pts, fmt.aprintf("%s,%s", fmt_num(w[0]), fmt_num(w[1])))
			xml_set(ee, "cdec:waypoints", strings.join(pts[:], ";"))
		}
	}
}

@(private = "file")
write_sequence :: proc(parent: ^Xml_Element, seq: ^Sequence) {
	el := xml_sub(parent, "packagedElement")
	xml_set(el, "xmi:type", "uml:Interaction")
	xml_set(el, "xmi:id", sequence_stable_id(seq))
	xml_set(el, "name", seq.name)
	set_status(el, seq.status)
	if loc, ok := seq.location.?; ok do set_location(el, loc)
	for l in seq.lifelines {
		ll := xml_sub(el, "lifeline")
		xml_set(ll, "xmi:type", "uml:Lifeline")
		xml_set(ll, "name", l.name)
		xml_set(ll, "cdec:represents", l.represents)
		if x, ok := l.column_x.?; ok do xml_set(ll, "cdec:columnX", py_float_repr(x))
		set_status(ll, l.status)
	}
	for m in seq.messages {
		me := xml_sub(el, "message")
		xml_set(me, "xmi:type", "uml:Message")
		xml_set(me, "name", m.label)
		xml_set(me, "cdec:sender", m.sender)
		xml_set(me, "cdec:receiver", m.receiver)
		if m.is_return do xml_set(me, "cdec:isReturn", "true")
		if m.guard != "" do xml_set(me, "cdec:guard", m.guard)
		set_status(me, m.status)
	}
	for f in seq.fragments {
		fe := xml_sub(el, "fragment")
		xml_set(fe, "xmi:type", "uml:CombinedFragment")
		xml_set(fe, "cdec:kind", f.kind)
		xml_set(fe, "name", f.label)
		xml_set(fe, "cdec:startRow", fmt.aprintf("%d", f.start_row))
		xml_set(fe, "cdec:endRow", fmt.aprintf("%d", f.end_row))
		set_status(fe, f.status)
	}
}

// `<ownedComment>` with an id derived from its owner, so output is stable.
@(private = "file")
write_comment :: proc(parent: ^Xml_Element, text: Maybe(string), owner_key: string) {
	t, ok := text.?
	if !ok || t == "" do return
	el := xml_sub(parent, "ownedComment")
	xml_set(el, "xmi:type", "uml:Comment")
	h := sha1_hex(fmt.tprintf("comment|%s", owner_key))
	xml_set(el, "xmi:id", fmt.aprintf("comment-%s", h[:16]))
	xml_sub(el, "body").text = t
}

@(private = "file")
write_rules :: proc(parent: ^Xml_Element, rules: []Rule_Annotation) {
	for r in rules {
		el := xml_sub(parent, "cdec:rule")
		xml_set(el, "name", r.name)
		for a in r.args do xml_set(xml_sub(el, "cdec:arg"), "value", a)
		for k, i in r.kwargs.keys {
			kw := xml_sub(el, "cdec:kwarg")
			xml_set(kw, "key", k)
			xml_set(kw, "value", r.kwargs.values[i])
		}
	}
}

@(private = "file")
set_layout :: proc(el: ^Xml_Element, layout: Maybe(Layout)) {
	l, ok := layout.?
	if !ok do return
	xml_set(el, "cdec:x", fmt_num(l.x))
	xml_set(el, "cdec:y", fmt_num(l.y))
	xml_set(el, "cdec:width", fmt_num(l.width))
	xml_set(el, "cdec:height", fmt_num(l.height))
	if l.collapsed do xml_set(el, "cdec:collapsed", "true")
}

// Integral values stay integral, the rest go through repr.
fmt_num :: proc(n: f64) -> string {
	if n == f64(i64(n)) do return fmt.aprintf("%d", i64(n))
	return py_float_repr(n)
}

// ---------- reader ----------

xmi_parse :: proc(text: string, path: string) -> (^Project, string) {
	root, err := xml_parse(text)
	if err != "" do return nil, fmt.aprintf("%s: %s", path, err)
	model := xml_find(root, "uml:Model")
	if model == nil do return nil, fmt.aprintf("%s: no uml:Model element found", path)
	lang := xml_get(model, "cdec:sourceLanguage", "python")
	if !is_supported_language(lang) do lang = "python"
	project := new_project(lang)
	project.root_path = xml_get(model, "cdec:rootPath", "")
	if info_el := xml_find(model, "cdec:info"); info_el != nil do project.info = read_info(info_el)
	for child in xml_find_all(model, "packagedElement") {
		switch xml_get(child, "xmi:type") {
		case "uml:Package":
			append(&project.packages, read_package(child))
		case "uml:Activity":
			append(&project.activities, read_activity(child))
		case "uml:Interaction":
			append(&project.sequences, read_sequence(child))
		case "uml:Association":
			append(&project.associations, read_association(child))
		case "uml:Class", "uml:Interface", "uml:Enumeration":
			append(&ensure_root_package(project).classes, read_class(child))
		}
	}
	return project, ""
}

@(private = "file")
ensure_root_package :: proc(project: ^Project) -> ^Package {
	for p in project.packages do if p.qualified_name == "__root__" do return p
	p := new_package("__root__", "__root__")
	append(&project.packages, p)
	return p
}

@(private = "file")
read_info :: proc(el: ^Xml_Element) -> ^Model_Info {
	info := new(Model_Info)
	info.kind = xml_get(el, "kind")
	info.id = xml_get(el, "id")
	info.title = xml_get(el, "title")
	info.created = xml_get(el, "created")
	info.author = xml_get(el, "author")
	info.commit = xml_get(el, "commit")
	info.branch = xml_get(el, "branch")
	info.source = xml_get(el, "source")
	if info.kind == "" do info.kind = "snapshot"
	info.dirty = xml_get(el, "dirty") == "true"
	if r := xml_find(el, "cdec:rationale"); r != nil do info.rationale = r.text
	if base := xml_find(el, "cdec:basedOn"); base != nil do info.based_on = read_info(base)
	for note in xml_find_all(el, "cdec:note") {
		if k := xml_get(note, "element"); k != "" do str_map_set(&info.notes, k, note.text)
	}
	return info
}

@(private = "file")
opt_attr :: proc(el: ^Xml_Element, key: string) -> Maybe(string) {
	v := xml_get(el, key)
	if v == "" do return nil
	return v
}

@(private = "file")
read_association :: proc(el: ^Xml_Element) -> Association {
	return Association {
		source = xml_get(el, "cdec:source"),
		target = xml_get(el, "cdec:target"),
		name = opt_attr(el, "name"),
		source_multiplicity = opt_attr(el, "cdec:sourceMultiplicity"),
		target_multiplicity = opt_attr(el, "cdec:targetMultiplicity"),
		source_role = opt_attr(el, "cdec:sourceRole"),
		target_role = opt_attr(el, "cdec:targetRole"),
		status = read_status(el),
	}
}

@(private = "file")
read_package :: proc(el: ^Xml_Element) -> ^Package {
	name := xml_get(el, "name")
	p := new_package(name, xml_get(el, "cdec:qualifiedName", name))
	p.status = read_status(el)
	p.layout = read_layout(el)
	p.description = read_comment(el)
	for child in xml_find_all(el, "packagedElement") {
		switch xml_get(child, "xmi:type") {
		case "uml:Package":
			append(&p.sub_packages, read_package(child))
		case "uml:Class", "uml:Interface", "uml:Enumeration":
			append(&p.classes, read_class(child))
		}
	}
	return p
}

@(private = "file")
read_class :: proc(el: ^Xml_Element) -> ^Class {
	name := xml_get(el, "name")
	c := new_class(name, xml_get(el, "cdec:qualifiedName", name), xml_get(el, "cdec:kind", "class"))
	c.status = read_status(el)
	c.location = read_location(el)
	c.layout = read_layout(el)
	c.description = read_comment(el)
	c.rules = read_rules(el)
	for gen in xml_find_all(el, "generalization") do if b := xml_get(gen, "cdec:general"); b != "" do append(&c.bases, b)
	for d in xml_find_all(el, "cdec:dependency") do if t := xml_get(d, "type"); t != "" do append(&c.dependencies, t)
	for m in xml_find_all(el, "cdec:modifier") do if n := xml_get(m, "name"); n != "" do append(&c.modifiers, n)
	for a in xml_find_all(el, "ownedAttribute") {
		attr := Attribute {
			name        = xml_get(a, "name"),
			type        = xml_get(a, "cdec:type"),
			visibility  = read_visibility(xml_get(a, "visibility", "public")),
			is_static   = xml_get(a, "isStatic") == "true",
			is_readonly = xml_get(a, "isReadOnly") == "true",
			description = read_comment(a),
			status      = read_status(a),
		}
		if xml_has(a, "cdec:default") do attr.default = xml_get(a, "cdec:default")
		append(&c.attributes, attr)
	}
	for o in xml_find_all(el, "ownedOperation") {
		op := Operation {
			name        = xml_get(o, "name"),
			visibility  = read_visibility(xml_get(o, "visibility", "public")),
			is_static   = xml_get(o, "isStatic") == "true",
			is_abstract = xml_get(o, "isAbstract") == "true",
			description = read_comment(o),
			rules       = read_rules(o),
			status      = read_status(o),
		}
		for pe in xml_find_all(o, "ownedParameter") {
			if xml_get(pe, "direction", "in") == "return" {
				op.return_type = xml_get(pe, "cdec:type")
				continue
			}
			param := Parameter{name = xml_get(pe, "name"), type = xml_get(pe, "cdec:type")}
			if xml_has(pe, "cdec:default") do param.default = xml_get(pe, "cdec:default")
			append(&op.parameters, param)
		}
		append(&c.operations, op)
	}
	return c
}

@(private = "file")
read_rules :: proc(el: ^Xml_Element) -> [dynamic]Rule_Annotation {
	out: [dynamic]Rule_Annotation
	for re in xml_find_all(el, "cdec:rule") {
		name := xml_get(re, "name")
		if name == "" do continue
		r := Rule_Annotation{name = name}
		for a in xml_find_all(re, "cdec:arg") do append(&r.args, xml_get(a, "value"))
		for kw in xml_find_all(re, "cdec:kwarg") {
			if k := xml_get(kw, "key"); k != "" do str_map_set(&r.kwargs, k, xml_get(kw, "value"))
		}
		append(&out, r)
	}
	return out
}

@(private = "file")
read_activity :: proc(el: ^Xml_Element) -> ^Activity {
	act := new(Activity)
	act.name = xml_get(el, "name")
	act.granularity = xml_get(el, "cdec:granularity", "control-flow")
	act.status = read_status(el)
	act.location = read_location(el)
	for ne in xml_find_all(el, "node") {
		kind := "action"
		t := xml_get(ne, "xmi:type")
		for pair in NODE_XMI_TYPES do if pair[1] == t do kind = pair[0]
		append(&act.nodes, Activity_Node{id = xml_get(ne, "xmi:id"), kind = kind, label = xml_get(ne, "name"), status = read_status(ne), layout = read_layout(ne)})
	}
	for ee in xml_find_all(el, "edge") {
		edge := Activity_Edge{source = xml_get(ee, "source"), target = xml_get(ee, "target"), guard = xml_get(ee, "cdec:guard"), status = read_status(ee)}
		if raw := xml_get(ee, "cdec:waypoints"); raw != "" {
			wl: Edge_Layout
			for pair in strings.split(raw, ";") {
				if pair == "" do continue
				comma := strings.index_byte(pair, ',')
				if comma < 0 do continue
				x, ok1 := strconv.parse_f64(pair[:comma])
				y, ok2 := strconv.parse_f64(pair[comma + 1:])
				if ok1 && ok2 do append(&wl.waypoints, [2]f64{x, y})
			}
			if len(wl.waypoints) > 0 do edge.edge_layout = wl
		}
		append(&act.edges, edge)
	}
	return act
}

@(private = "file")
read_sequence :: proc(el: ^Xml_Element) -> ^Sequence {
	seq := new(Sequence)
	seq.name = xml_get(el, "name")
	seq.status = read_status(el)
	seq.location = read_location(el)
	for ll in xml_find_all(el, "lifeline") {
		l := Lifeline{name = xml_get(ll, "name"), represents = xml_get(ll, "cdec:represents"), status = read_status(ll)}
		if xml_has(ll, "cdec:columnX") {
			if x, ok := strconv.parse_f64(xml_get(ll, "cdec:columnX")); ok do l.column_x = x
		}
		append(&seq.lifelines, l)
	}
	for m in xml_find_all(el, "message") {
		append(&seq.messages, Message{sender = xml_get(m, "cdec:sender"), receiver = xml_get(m, "cdec:receiver"), label = xml_get(m, "name"), is_return = xml_get(m, "cdec:isReturn") == "true", guard = xml_get(m, "cdec:guard"), status = read_status(m)})
	}
	for f in xml_find_all(el, "fragment") {
		start, ok1 := strconv.parse_int(xml_get(f, "cdec:startRow", "0"))
		end, ok2 := strconv.parse_int(xml_get(f, "cdec:endRow", "0"))
		if !ok1 || !ok2 do continue
		kind := xml_get(f, "cdec:kind", "alt")
		if kind != "alt" && kind != "opt" && kind != "loop" do kind = "alt"
		append(&seq.fragments, Fragment{kind = kind, label = xml_get(f, "name"), start_row = start, end_row = end, status = read_status(f)})
	}
	return seq
}

@(private = "file")
read_comment :: proc(el: ^Xml_Element) -> Maybe(string) {
	comment := xml_find(el, "ownedComment")
	if comment == nil do return nil
	body := xml_find(comment, "body")
	if body == nil do return nil
	t := strings.trim_space(body.text)
	if t == "" do return nil
	return t
}

read_status_name :: proc(raw: string) -> Diff_Status {
	for name, s in DIFF_STATUS_NAMES do if name == raw do return s
	return .Unchanged
}

@(private = "file")
read_status :: proc(el: ^Xml_Element) -> Diff_Status {
	return read_status_name(xml_get(el, "cdec:status", "unchanged"))
}

read_visibility :: proc(raw: string) -> Visibility {
	for name, v in VISIBILITY_NAMES do if name == raw do return v
	return .Public
}

@(private = "file")
read_location :: proc(el: ^Xml_Element) -> Maybe(Source_Location) {
	file := xml_get(el, "cdec:file")
	if file == "" do return nil
	start, ok1 := strconv.parse_int(xml_get(el, "cdec:startLine", "0"))
	end, ok2 := strconv.parse_int(xml_get(el, "cdec:endLine", "0"))
	if !ok1 || !ok2 do return nil
	return Source_Location{file = file, start_line = start, end_line = end}
}

@(private = "file")
read_layout :: proc(el: ^Xml_Element) -> Maybe(Layout) {
	if !xml_has(el, "cdec:x") && !xml_has(el, "cdec:y") do return nil
	num :: proc(el: ^Xml_Element, key: string) -> (f64, bool) {
		raw := xml_get(el, key, "0")
		if raw == "" do raw = "0"
		return strconv.parse_f64(raw)
	}
	x, ok1 := num(el, "cdec:x")
	y, ok2 := num(el, "cdec:y")
	w, ok3 := num(el, "cdec:width")
	h, ok4 := num(el, "cdec:height")
	if !(ok1 && ok2 && ok3 && ok4) do return nil
	return Layout{x = x, y = y, width = w, height = h, collapsed = xml_get(el, "cdec:collapsed") == "true"}
}
