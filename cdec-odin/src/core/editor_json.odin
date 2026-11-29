// The editor JSON shape (`core/editor_io.py`) and the extension-dispatched
// model files (`core/model_io.py`). The JSON is `dataclasses.asdict` of the
// model, so the key order below is the field order of the Python dataclasses.
package core

import "core:fmt"
import "core:strings"

@(private = "file")
opt :: proc(v: Maybe(string)) -> Value {
	if s, ok := v.?; ok do return s
	return Null{}
}

@(private = "file")
loc_json :: proc(l: Maybe(Source_Location)) -> Value {
	loc, ok := l.?
	if !ok do return Null{}
	m := new_map()
	map_set(m, "file", loc.file)
	map_set(m, "start_line", i64(loc.start_line))
	map_set(m, "end_line", i64(loc.end_line))
	return m
}

@(private = "file")
layout_json :: proc(l: Maybe(Layout)) -> Value {
	lay, ok := l.?
	if !ok do return Null{}
	m := new_map()
	map_set(m, "x", lay.x)
	map_set(m, "y", lay.y)
	map_set(m, "width", lay.width)
	map_set(m, "height", lay.height)
	map_set(m, "collapsed", lay.collapsed)
	return m
}

@(private = "file")
strs_json :: proc(xs: []string) -> Value {
	l: List
	for x in xs do append(&l, x)
	return l
}

@(private = "file")
rules_json :: proc(rules: []Rule_Annotation) -> Value {
	l: List
	for r in rules {
		m := new_map()
		map_set(m, "name", r.name)
		map_set(m, "args", strs_json(r.args[:]))
		kw := new_map()
		for k, i in r.kwargs.keys do map_set(kw, k, r.kwargs.values[i])
		map_set(m, "kwargs", kw)
		append(&l, m)
	}
	return l
}

@(private = "file")
status :: proc(s: Diff_Status) -> Value {return DIFF_STATUS_NAMES[s]}

info_json :: proc(info: ^Model_Info) -> Value {
	if info == nil do return Null{}
	m := new_map()
	map_set(m, "kind", info.kind)
	map_set(m, "id", info.id)
	map_set(m, "title", info.title)
	map_set(m, "created", info.created)
	map_set(m, "author", info.author)
	map_set(m, "commit", info.commit)
	map_set(m, "branch", info.branch)
	map_set(m, "dirty", info.dirty)
	map_set(m, "source", info.source)
	map_set(m, "rationale", info.rationale)
	map_set(m, "based_on", info_json(info.based_on))
	notes := new_map()
	for k, i in info.notes.keys do map_set(notes, k, info.notes.values[i])
	map_set(m, "notes", notes)
	return m
}

@(private = "file")
class_json :: proc(c: ^Class) -> Value {
	m := new_map()
	map_set(m, "name", c.name)
	map_set(m, "qualified_name", c.qualified_name)
	map_set(m, "kind", c.kind)
	attrs: List
	for a in c.attributes {
		am := new_map()
		map_set(am, "name", a.name)
		map_set(am, "type", a.type)
		map_set(am, "visibility", VISIBILITY_NAMES[a.visibility])
		map_set(am, "is_static", a.is_static)
		map_set(am, "is_readonly", a.is_readonly)
		map_set(am, "default", opt(a.default))
		map_set(am, "description", opt(a.description))
		map_set(am, "status", status(a.status))
		append(&attrs, am)
	}
	map_set(m, "attributes", attrs)
	ops: List
	for op in c.operations {
		om := new_map()
		map_set(om, "name", op.name)
		params: List
		for p in op.parameters {
			pm := new_map()
			map_set(pm, "name", p.name)
			map_set(pm, "type", p.type)
			map_set(pm, "default", opt(p.default))
			append(&params, pm)
		}
		map_set(om, "parameters", params)
		map_set(om, "return_type", op.return_type)
		map_set(om, "visibility", VISIBILITY_NAMES[op.visibility])
		map_set(om, "is_static", op.is_static)
		map_set(om, "is_abstract", op.is_abstract)
		map_set(om, "description", opt(op.description))
		map_set(om, "rules", rules_json(op.rules[:]))
		map_set(om, "status", status(op.status))
		append(&ops, om)
	}
	map_set(m, "operations", ops)
	map_set(m, "bases", strs_json(c.bases[:]))
	map_set(m, "location", loc_json(c.location))
	map_set(m, "layout", layout_json(c.layout))
	map_set(m, "description", opt(c.description))
	map_set(m, "rules", rules_json(c.rules[:]))
	map_set(m, "status", status(c.status))
	map_set(m, "dependencies", strs_json(c.dependencies[:]))
	map_set(m, "modifiers", strs_json(c.modifiers[:]))
	return m
}

@(private = "file")
package_json :: proc(p: ^Package) -> Value {
	m := new_map()
	map_set(m, "name", p.name)
	map_set(m, "qualified_name", p.qualified_name)
	classes: List
	for c in p.classes do append(&classes, class_json(c))
	map_set(m, "classes", classes)
	subs: List
	for s in p.sub_packages do append(&subs, package_json(s))
	map_set(m, "sub_packages", subs)
	map_set(m, "layout", layout_json(p.layout))
	map_set(m, "description", opt(p.description))
	map_set(m, "status", status(p.status))
	return m
}

project_to_json :: proc(project: ^Project) -> Value {
	m := new_map()
	map_set(m, "source_language", project.source_language)
	pkgs: List
	for p in project.packages do append(&pkgs, package_json(p))
	map_set(m, "packages", pkgs)
	acts: List
	for a in project.activities {
		am := new_map()
		map_set(am, "name", a.name)
		nodes: List
		for n in a.nodes {
			nm := new_map()
			map_set(nm, "id", n.id)
			map_set(nm, "kind", n.kind)
			map_set(nm, "label", n.label)
			map_set(nm, "layout", layout_json(n.layout))
			map_set(nm, "status", status(n.status))
			append(&nodes, nm)
		}
		map_set(am, "nodes", nodes)
		edges: List
		for e in a.edges {
			em := new_map()
			map_set(em, "source", e.source)
			map_set(em, "target", e.target)
			map_set(em, "guard", e.guard)
			if wl, ok := e.edge_layout.?; ok {
				wm := new_map()
				pts: List
				for w in wl.waypoints {
					pt: List
					append(&pt, w[0])
					append(&pt, w[1])
					append(&pts, pt)
				}
				map_set(wm, "waypoints", pts)
				map_set(em, "edge_layout", wm)
			} else {
				map_set(em, "edge_layout", Null{})
			}
			map_set(em, "status", status(e.status))
			append(&edges, em)
		}
		map_set(am, "edges", edges)
		map_set(am, "location", loc_json(a.location))
		map_set(am, "granularity", a.granularity)
		map_set(am, "status", status(a.status))
		append(&acts, am)
	}
	map_set(m, "activities", acts)
	seqs: List
	for s in project.sequences {
		sm := new_map()
		map_set(sm, "name", s.name)
		lls: List
		for l in s.lifelines {
			lm := new_map()
			map_set(lm, "name", l.name)
			map_set(lm, "represents", l.represents)
			if x, ok := l.column_x.?; ok do map_set(lm, "column_x", x)
			else do map_set(lm, "column_x", Null{})
			map_set(lm, "status", status(l.status))
			append(&lls, lm)
		}
		map_set(sm, "lifelines", lls)
		msgs: List
		for msg in s.messages {
			mm := new_map()
			map_set(mm, "sender", msg.sender)
			map_set(mm, "receiver", msg.receiver)
			map_set(mm, "label", msg.label)
			map_set(mm, "is_return", msg.is_return)
			map_set(mm, "guard", msg.guard)
			map_set(mm, "status", status(msg.status))
			append(&msgs, mm)
		}
		map_set(sm, "messages", msgs)
		frags: List
		for f in s.fragments {
			fm := new_map()
			map_set(fm, "kind", f.kind)
			map_set(fm, "label", f.label)
			map_set(fm, "start_row", i64(f.start_row))
			map_set(fm, "end_row", i64(f.end_row))
			map_set(fm, "status", status(f.status))
			append(&frags, fm)
		}
		map_set(sm, "fragments", frags)
		map_set(sm, "location", loc_json(s.location))
		map_set(sm, "status", status(s.status))
		append(&seqs, sm)
	}
	map_set(m, "sequences", seqs)
	assocs: List
	for a in project.associations {
		am := new_map()
		map_set(am, "source", a.source)
		map_set(am, "target", a.target)
		map_set(am, "name", opt(a.name))
		map_set(am, "source_multiplicity", opt(a.source_multiplicity))
		map_set(am, "target_multiplicity", opt(a.target_multiplicity))
		map_set(am, "source_role", opt(a.source_role))
		map_set(am, "target_role", opt(a.target_role))
		map_set(am, "status", status(a.status))
		append(&assocs, am)
	}
	map_set(m, "associations", assocs)
	map_set(m, "root_path", project.root_path)
	map_set(m, "info", info_json(project.info))
	return m
}

// ---------- reader ----------

@(private = "file")
get_list :: proc(m: ^Map, key: string) -> List {
	v, _ := map_get(m, key)
	l, _ := v.(List)
	return l
}

// `raw.get(key, "")` that keeps any present string.
@(private = "file")
gs :: proc(m: ^Map, key: string, default := "") -> string {return get_str_keep(m, key, default)}

// `raw.get(key) or None`
@(private = "file")
gopt :: proc(m: ^Map, key: string) -> Maybe(string) {
	v, ok := map_get(m, key)
	if !ok || !truthy(v) do return nil
	return value_str(v)
}

// `raw.get(key)`: None stays None, an empty string stays "".
@(private = "file")
gdefault :: proc(m: ^Map, key: string) -> Maybe(string) {
	v, ok := map_get(m, key)
	if !ok || is_null(v) do return nil
	return value_str(v)
}

@(private = "file")
num :: proc(m: ^Map, key: string) -> f64 {
	v, _ := map_get(m, key)
	#partial switch x in v {
	case i64:
		return f64(x)
	case f64:
		return x
	}
	return 0
}

@(private = "file")
gint :: proc(m: ^Map, key: string) -> int {return int(num(m, key))}

@(private = "file")
status_of :: proc(m: ^Map) -> Diff_Status {
	return read_status_name(get_str(m, "status", "unchanged"))
}

@(private = "file")
layout_of :: proc(v: Value) -> Maybe(Layout) {
	m := as_map(v)
	if m == nil || !truthy(v) do return nil
	return Layout{x = num(m, "x"), y = num(m, "y"), width = num(m, "width"), height = num(m, "height"), collapsed = get_bool(m, "collapsed")}
}

@(private = "file")
location_of :: proc(v: Value) -> Maybe(Source_Location) {
	m := as_map(v)
	if m == nil || !truthy(v) do return nil
	return Source_Location{file = gs(m, "file"), start_line = gint(m, "start_line"), end_line = gint(m, "end_line")}
}

@(private = "file")
rules_of :: proc(v: Value) -> [dynamic]Rule_Annotation {
	out: [dynamic]Rule_Annotation
	l, _ := v.(List)
	for item in l {
		m := as_map(item)
		if m == nil || !truthy(item) || get_str(m, "name") == "" do continue
		r := Rule_Annotation{name = get_str(m, "name")}
		for a in get_list(m, "args") do append(&r.args, value_str(a))
		kv, _ := map_get(m, "kwargs")
		if kw := as_map(kv); kw != nil {
			for k, i in kw.keys do str_map_set(&r.kwargs, k, value_str(kw.values[i]))
		}
		append(&out, r)
	}
	return out
}

@(private = "file")
info_of :: proc(v: Value) -> ^Model_Info {
	m := as_map(v)
	if m == nil do return nil
	info := new(Model_Info)
	kind := get_str(m, "kind")
	info.kind = kind if kind == "snapshot" || kind == "design" else "snapshot"
	info.id = get_str(m, "id")
	info.title = get_str(m, "title")
	info.created = get_str(m, "created")
	info.author = get_str(m, "author")
	info.commit = get_str(m, "commit")
	info.branch = get_str(m, "branch")
	info.source = get_str(m, "source")
	info.rationale = get_str(m, "rationale")
	dv, _ := map_get(m, "dirty")
	if b, ok := dv.(bool); ok do info.dirty = b
	bv, _ := map_get(m, "based_on")
	info.based_on = info_of(bv)
	nv, _ := map_get(m, "notes")
	if notes := as_map(nv); notes != nil {
		for k, i in notes.keys do if truthy(notes.values[i]) do str_map_set(&info.notes, k, value_str(notes.values[i]))
	}
	return info
}

@(private = "file")
package_of :: proc(m: ^Map) -> ^Package {
	name := gs(m, "name")
	p := new_package(name, gs(m, "qualified_name", name))
	for cv in get_list(m, "classes") do if cm := as_map(cv); cm != nil do append(&p.classes, class_of(cm))
	for sv in get_list(m, "sub_packages") do if sm := as_map(sv); sm != nil do append(&p.sub_packages, package_of(sm))
	lv, _ := map_get(m, "layout")
	p.layout = layout_of(lv)
	p.description = gopt(m, "description")
	p.status = status_of(m)
	return p
}

@(private = "file")
visibility_of :: proc(m: ^Map) -> Visibility {
	return read_visibility(get_str(m, "visibility", "public"))
}

@(private = "file")
class_of :: proc(m: ^Map) -> ^Class {
	name := gs(m, "name")
	kind := gs(m, "kind", "class")
	if !is_class_kind(kind) do kind = "class"
	c := new_class(name, gs(m, "qualified_name", name), kind)
	for av in get_list(m, "attributes") {
		am := as_map(av)
		if am == nil do continue
		append(&c.attributes, Attribute{name = gs(am, "name"), type = gs(am, "type"), visibility = visibility_of(am), is_static = get_bool(am, "is_static"), is_readonly = get_bool(am, "is_readonly"), default = gdefault(am, "default"), description = gopt(am, "description"), status = status_of(am)})
	}
	for ov in get_list(m, "operations") {
		om := as_map(ov)
		if om == nil do continue
		op := Operation{name = gs(om, "name"), return_type = gs(om, "return_type"), visibility = visibility_of(om), is_static = get_bool(om, "is_static"), is_abstract = get_bool(om, "is_abstract"), description = gopt(om, "description"), status = status_of(om)}
		for pv in get_list(om, "parameters") {
			pm := as_map(pv)
			if pm == nil do continue
			append(&op.parameters, Parameter{name = gs(pm, "name"), type = gs(pm, "type"), default = gdefault(pm, "default")})
		}
		rv, _ := map_get(om, "rules")
		op.rules = rules_of(rv)
		append(&c.operations, op)
	}
	for b in get_list(m, "bases") do append(&c.bases, value_str(b))
	for d in get_list(m, "dependencies") do append(&c.dependencies, value_str(d))
	for x in get_list(m, "modifiers") do append(&c.modifiers, value_str(x))
	lv, _ := map_get(m, "location")
	c.location = location_of(lv)
	yv, _ := map_get(m, "layout")
	c.layout = layout_of(yv)
	c.description = gopt(m, "description")
	rv, _ := map_get(m, "rules")
	c.rules = rules_of(rv)
	c.status = status_of(m)
	return c
}

project_from_json :: proc(data: ^Map) -> ^Project {
	lang := gs(data, "source_language", "python")
	if !is_supported_language(lang) do lang = "python"
	project := new_project(lang)
	project.root_path = get_str(data, "root_path")
	for pv in get_list(data, "packages") do if pm := as_map(pv); pm != nil do append(&project.packages, package_of(pm))
	for av in get_list(data, "activities") {
		am := as_map(av)
		if am == nil do continue
		act := new(Activity)
		act.name = gs(am, "name")
		gran := gs(am, "granularity", "control-flow")
		act.granularity = gran if gran == "control-flow" || gran == "statement" || gran == "calls" else "control-flow"
		for nv in get_list(am, "nodes") {
			nm := as_map(nv)
			if nm == nil do continue
			kind := gs(nm, "kind", "action")
			valid := false
			for k in ACTIVITY_NODE_KINDS do if k == kind do valid = true
			lv, _ := map_get(nm, "layout")
			append(&act.nodes, Activity_Node{id = gs(nm, "id"), kind = kind if valid else "action", label = gs(nm, "label"), layout = layout_of(lv), status = status_of(nm)})
		}
		for ev in get_list(am, "edges") {
			em := as_map(ev)
			if em == nil do continue
			append(&act.edges, Activity_Edge{source = gs(em, "source"), target = gs(em, "target"), guard = gs(em, "guard"), status = status_of(em)})
		}
		lv, _ := map_get(am, "location")
		act.location = location_of(lv)
		act.status = status_of(am)
		append(&project.activities, act)
	}
	for sv in get_list(data, "sequences") {
		sm := as_map(sv)
		if sm == nil do continue
		seq := new(Sequence)
		seq.name = gs(sm, "name")
		for lv in get_list(sm, "lifelines") {
			lm := as_map(lv)
			if lm == nil do continue
			l := Lifeline{name = gs(lm, "name"), represents = gs(lm, "represents"), status = status_of(lm)}
			if cx, ok := map_get(lm, "column_x"); ok && !is_null(cx) do l.column_x = num(lm, "column_x")
			append(&seq.lifelines, l)
		}
		for mv in get_list(sm, "messages") {
			mm := as_map(mv)
			if mm == nil do continue
			append(&seq.messages, Message{sender = gs(mm, "sender"), receiver = gs(mm, "receiver"), label = gs(mm, "label"), is_return = get_bool(mm, "is_return"), guard = gs(mm, "guard"), status = status_of(mm)})
		}
		for fv in get_list(sm, "fragments") {
			fm := as_map(fv)
			if fm == nil do continue
			append(&seq.fragments, Fragment{kind = gs(fm, "kind", "alt"), label = gs(fm, "label"), start_row = gint(fm, "start_row"), end_row = gint(fm, "end_row"), status = status_of(fm)})
		}
		lv, _ := map_get(sm, "location")
		seq.location = location_of(lv)
		seq.status = status_of(sm)
		append(&project.sequences, seq)
	}
	for av in get_list(data, "associations") {
		am := as_map(av)
		if am == nil do continue
		append(&project.associations, Association{source = gs(am, "source"), target = gs(am, "target"), name = gopt(am, "name"), source_multiplicity = gopt(am, "source_multiplicity"), target_multiplicity = gopt(am, "target_multiplicity"), source_role = gopt(am, "source_role"), target_role = gopt(am, "target_role"), status = status_of(am)})
	}
	iv, _ := map_get(data, "info")
	project.info = info_of(iv)
	return project
}

// ---------- model files ----------

model_codec :: proc(path: string) -> (suffix: string, err: string) {
	s := strings.to_lower(path_suffix(path))
	if s != ".xmi" && s != ".json" {
		return "", fmt.aprintf("unsupported model file extension %s for %s (expected one of: .xmi, .json)", py_repr(s), path)
	}
	return s, ""
}

// Read a Project from `.xmi` (XMI 2.1) or `.json` (editor JSON).
load_model :: proc(path: string) -> (project: ^Project, err: string) {
	suffix, cerr := model_codec(path)
	if cerr != "" do return nil, cerr
	if suffix == ".json" {
		text, ok := read_text(path)
		if !ok do return nil, fmt.aprintf("cannot read %s", path)
		v, jerr := json_parse(text)
		if jerr != "" do return nil, fmt.aprintf("%s: %s", path, jerr)
		m := as_map(v)
		if m == nil do return nil, fmt.aprintf("%s: top-level JSON value must be an object", path)
		return project_from_json(m), ""
	}
	data, ok := read_bytes(path)
	if !ok do return nil, fmt.aprintf("cannot read %s", path)
	return xmi_parse(string(data), path)
}

// Write a Project to `.xmi` or `.json`, chosen by the extension.
save_model :: proc(project: ^Project, path: string) -> (err: string) {
	suffix, cerr := model_codec(path)
	if cerr != "" do return cerr
	ok := false
	if suffix == ".json" {
		ok = write_text(path, strings.concatenate({json_dumps(project_to_json(project), 2), "\n"}))
	} else {
		ok = write_bytes(path, transmute([]byte)xmi_serialize(project))
	}
	if !ok do return fmt.aprintf("cannot write %s", path)
	return ""
}
