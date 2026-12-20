// Diff two projects into one annotated project (`core/diff.py`), and resolve
// attribute types to project classes (`core/associations.py`).
package core

import "core:fmt"
import "core:slice"
import "core:strings"

// `{key(x): x for x in xs}`: the first position of a key, the last value.
@(private = "file")
Index :: struct($T: typeid) {
	keys:   [dynamic]string,
	values: [dynamic]T,
}

@(private = "file")
index_put :: proc(idx: ^Index($T), key: string, v: T) {
	for k, i in idx.keys {
		if k == key {
			idx.values[i] = v
			return
		}
	}
	append(&idx.keys, key)
	append(&idx.values, v)
}

@(private = "file")
index_get :: proc(idx: ^Index($T), key: string) -> (T, bool) {
	for k, i in idx.keys do if k == key do return idx.values[i], true
	zero: T
	return zero, false
}

diff_projects :: proc(old, new: ^Project) -> (^Project, string) {
	if old.source_language != new.source_language {
		return nil, fmt.aprintf("cannot diff across languages: %s -> %s", old.source_language, new.source_language)
	}
	result := new_project(new.source_language)
	result.root_path = new.root_path
	result.info = new.info
	result.packages = diff_package_lists(old.packages[:], new.packages[:])
	result.activities = diff_activities(old.activities[:], new.activities[:])
	result.sequences = diff_sequences(old.sequences[:], new.sequences[:])
	return result, ""
}

@(private = "file")
diff_package_lists :: proc(old, new: []^Package) -> [dynamic]^Package {
	ob, nb: Index(^Package)
	for p in old do index_put(&ob, p.qualified_name, p)
	for p in new do index_put(&nb, p.qualified_name, p)
	out: [dynamic]^Package
	for qn, i in nb.keys {
		if o, ok := index_get(&ob, qn); ok do append(&out, diff_package(o, nb.values[i]))
		else do append(&out, mark_subtree(nb.values[i], .Added))
	}
	for qn, i in ob.keys {
		if _, ok := index_get(&nb, qn); !ok do append(&out, mark_subtree(ob.values[i], .Removed))
	}
	return out
}

@(private = "file")
diff_package :: proc(old, new: ^Package) -> ^Package {
	merged := new_package(new.name, new.qualified_name)
	merged.classes = diff_class_lists(old.classes[:], new.classes[:])
	merged.sub_packages = diff_package_lists(old.sub_packages[:], new.sub_packages[:])
	merged.status = .Unchanged
	for c in merged.classes do if c.status != .Unchanged do merged.status = .Changed
	for p in merged.sub_packages do if p.status != .Unchanged do merged.status = .Changed
	return merged
}

@(private = "file")
mark_subtree :: proc(pkg: ^Package, status: Diff_Status) -> ^Package {
	out := clone_package(pkg)
	mark_in_place(out, status)
	return out
}

@(private = "file")
mark_in_place :: proc(pkg: ^Package, status: Diff_Status) {
	pkg.status = status
	for c in pkg.classes do mark_class_in_place(c, status)
	for s in pkg.sub_packages do mark_in_place(s, status)
}

@(private = "file")
mark_class_in_place :: proc(c: ^Class, status: Diff_Status) {
	c.status = status
	for &a in c.attributes do a.status = status
	for &o in c.operations do o.status = status
}

@(private = "file")
diff_class_lists :: proc(old, new: []^Class) -> [dynamic]^Class {
	ob, nb: Index(^Class)
	for c in old do index_put(&ob, c.qualified_name, c)
	for c in new do index_put(&nb, c.qualified_name, c)
	out: [dynamic]^Class
	for qn, i in nb.keys {
		if o, ok := index_get(&ob, qn); ok {
			append(&out, diff_class(o, nb.values[i]))
		} else {
			c := clone_class(nb.values[i])
			mark_class_in_place(c, .Added)
			append(&out, c)
		}
	}
	for qn, i in ob.keys {
		if _, ok := index_get(&nb, qn); !ok {
			c := clone_class(ob.values[i])
			mark_class_in_place(c, .Removed)
			append(&out, c)
		}
	}
	return out
}

@(private = "file")
diff_class :: proc(old, new: ^Class) -> ^Class {
	merged := clone_class(new)
	merged.attributes = diff_attributes(old.attributes[:], new.attributes[:])
	merged.operations = diff_operations(old.operations[:], new.operations[:])
	changed := false
	for a in merged.attributes do if a.status != .Unchanged do changed = true
	for o in merged.operations do if o.status != .Unchanged do changed = true
	ob := sorted_strings(old.bases[:])
	nb := sorted_strings(new.bases[:])
	if !slice.equal(ob[:], nb[:]) do changed = true
	if !rules_eq(old.rules[:], new.rules[:]) do changed = true
	merged.status = .Changed if changed else .Unchanged
	return merged
}

// Members match by signature, so a same-name-different-type member is a
// removed + added pair.
@(private = "file")
diff_attributes :: proc(old, new: []Attribute) -> [dynamic]Attribute {
	ob, nb: Index(Attribute)
	for a in old do index_put(&ob, attribute_signature(a), a)
	for a in new do index_put(&nb, attribute_signature(a), a)
	out: [dynamic]Attribute
	for sig, i in nb.keys {
		m := nb.values[i]
		_, ok := index_get(&ob, sig)
		m.status = .Unchanged if ok else .Added
		append(&out, m)
	}
	for sig, i in ob.keys {
		if _, ok := index_get(&nb, sig); !ok {
			m := ob.values[i]
			m.status = .Removed
			append(&out, m)
		}
	}
	return out
}

@(private = "file")
diff_operations :: proc(old, new: []Operation) -> [dynamic]Operation {
	ob, nb: Index(Operation)
	for o in old do index_put(&ob, operation_signature(o), o)
	for o in new do index_put(&nb, operation_signature(o), o)
	out: [dynamic]Operation
	for sig, i in nb.keys {
		m := clone_operation(nb.values[i])
		if o, ok := index_get(&ob, sig); ok {
			m.status = .Unchanged if rules_eq(o.rules[:], m.rules[:]) else .Changed
		} else {
			m.status = .Added
		}
		append(&out, m)
	}
	for sig, i in ob.keys {
		if _, ok := index_get(&nb, sig); !ok {
			m := clone_operation(ob.values[i])
			m.status = .Removed
			append(&out, m)
		}
	}
	return out
}

@(private = "file")
diff_activities :: proc(old, new: []^Activity) -> [dynamic]^Activity {
	ob, nb: Index(^Activity)
	for a in old do index_put(&ob, a.name, a)
	for a in new do index_put(&nb, a.name, a)
	out: [dynamic]^Activity
	for name, i in nb.keys {
		if o, ok := index_get(&ob, name); ok {
			append(&out, diff_activity(o, nb.values[i]))
		} else {
			a := clone_activity(nb.values[i])
			a.status = .Added
			append(&out, a)
		}
	}
	for name, i in ob.keys {
		if _, ok := index_get(&nb, name); !ok {
			a := clone_activity(ob.values[i])
			a.status = .Removed
			append(&out, a)
		}
	}
	return out
}

// Nodes match on (kind, label); edges on the (kind, label) of both ends and
// the guard, so renumbered node ids do not ghost every edge.
@(private = "file")
diff_activity :: proc(old, new: ^Activity) -> ^Activity {
	merged := clone_activity(new)
	node_key :: proc(n: Activity_Node) -> string {return fmt.tprintf("%s\x00%s", n.kind, n.label)}
	old_keys: map[string]bool
	for n in old.nodes do old_keys[node_key(n)] = true
	merged_keys: map[string]bool
	for n in merged.nodes do merged_keys[node_key(n)] = true
	for &n in merged.nodes do n.status = .Unchanged if node_key(n) in old_keys else .Added
	for n in old.nodes {
		if node_key(n) not_in merged_keys {
			g := n
			g.status = .Removed
			append(&merged.nodes, g)
		}
	}
	edge_key :: proc(e: Activity_Edge, nodes: []Activity_Node) -> string {
		end :: proc(id: string, nodes: []Activity_Node) -> string {
			// `{n.id: n}` keeps the last node of an id.
			found := -1
			for n, i in nodes do if n.id == id do found = i
			if found < 0 do return fmt.tprintf("<none>\x00%s", id)
			return fmt.tprintf("%s\x00%s", nodes[found].kind, nodes[found].label)
		}
		return fmt.tprintf("%s\x01%s\x01%s", end(e.source, nodes), end(e.target, nodes), e.guard)
	}
	old_edges: map[string]bool
	for e in old.edges do old_edges[edge_key(e, old.nodes[:])] = true
	new_edges: map[string]bool
	for e in merged.edges do new_edges[edge_key(e, merged.nodes[:])] = true
	for &e in merged.edges do e.status = .Unchanged if edge_key(e, merged.nodes[:]) in old_edges else .Added
	for e in old.edges {
		if edge_key(e, old.nodes[:]) not_in new_edges {
			g := e
			g.status = .Removed
			append(&merged.edges, g)
		}
	}
	changed := false
	for n in merged.nodes do if n.status != .Unchanged do changed = true
	for e in merged.edges do if e.status != .Unchanged do changed = true
	merged.status = .Changed if changed else .Unchanged
	return merged
}

@(private = "file")
diff_sequences :: proc(old, new: []^Sequence) -> [dynamic]^Sequence {
	ob, nb: Index(^Sequence)
	for s in old do index_put(&ob, s.name, s)
	for s in new do index_put(&nb, s.name, s)
	out: [dynamic]^Sequence
	for name, i in nb.keys {
		if o, ok := index_get(&ob, name); ok {
			append(&out, diff_sequence(o, nb.values[i]))
		} else {
			s := clone_sequence(nb.values[i])
			s.status = .Added
			append(&out, s)
		}
	}
	for name, i in ob.keys {
		if _, ok := index_get(&nb, name); !ok {
			s := clone_sequence(ob.values[i])
			s.status = .Removed
			append(&out, s)
		}
	}
	return out
}

@(private = "file")
diff_sequence :: proc(old, new: ^Sequence) -> ^Sequence {
	merged := clone_sequence(new)
	msg_key :: proc(m: Message) -> string {return fmt.tprintf("%s\x00%s\x00%s\x00%s\x00%v", m.sender, m.receiver, m.label, m.guard, m.is_return)}
	frag_key :: proc(f: Fragment) -> string {return fmt.tprintf("%s\x00%s\x00%d\x00%d", f.kind, f.label, f.start_row, f.end_row)}
	old_msgs, new_msgs, old_lls, new_lls, old_frags, new_frags: map[string]bool
	for m in old.messages do old_msgs[msg_key(m)] = true
	for m in new.messages do new_msgs[msg_key(m)] = true
	for l in old.lifelines do old_lls[l.name] = true
	for l in new.lifelines do new_lls[l.name] = true
	for f in old.fragments do old_frags[frag_key(f)] = true
	for f in new.fragments do new_frags[frag_key(f)] = true

	for &m in merged.messages do m.status = .Unchanged if msg_key(m) in old_msgs else .Added
	// Python iterates a set difference here; this keeps the order of `old`.
	seen: map[string]bool
	for m in old.messages {
		k := msg_key(m)
		if k in new_msgs || k in seen do continue
		seen[k] = true
		g := m
		g.status = .Removed
		append(&merged.messages, g)
	}
	for &l in merged.lifelines do l.status = .Unchanged if l.name in old_lls else .Added
	clear(&seen)
	for l in old.lifelines {
		if l.name in new_lls || l.name in seen do continue
		seen[l.name] = true
		g := l
		g.status = .Removed
		append(&merged.lifelines, g)
	}
	for &f in merged.fragments do f.status = .Unchanged if frag_key(f) in old_frags else .Added
	clear(&seen)
	for f in old.fragments {
		k := frag_key(f)
		if k in new_frags || k in seen do continue
		seen[k] = true
		g := f
		g.status = .Removed
		append(&merged.fragments, g)
	}
	same_set :: proc(a, b: map[string]bool) -> bool {
		if len(a) != len(b) do return false
		for k in a do if k not_in b do return false
		return true
	}
	changed := !same_set(old_msgs, new_msgs) || !same_set(old_lls, new_lls) || !same_set(old_frags, new_frags)
	merged.status = .Changed if changed else .Unchanged
	return merged
}

// ---------- associations ----------

COLLECTION_WRAPPERS := [?]string{"List", "IList", "IReadOnlyList", "ICollection", "IReadOnlyCollection", "IEnumerable", "HashSet", "ISet", "Queue", "Stack", "ObservableCollection", "ConcurrentBag", "ConcurrentQueue", "list", "set", "tuple", "frozenset", "Iterable", "Sequence", "Collection", "Set", "FrozenSet", "Tuple", "Array", "ReadonlyArray"}
DICTIONARY_HEADS := [?]string{"Dictionary", "IDictionary", "IReadOnlyDictionary", "dict", "Map", "Mapping", "Dict"}

@(private = "file")
in_list :: proc(list: []string, s: string) -> bool {
	for x in list do if x == s do return true
	return false
}

// Qualified and (when unambiguous) short class names -> qualified name.
build_class_index :: proc(project: ^Project) -> ^map[string]string {
	if project.assoc_index != nil do return project.assoc_index
	index := new(map[string]string)
	short_counts: map[string]int
	classes := iter_classes(project)
	for c in classes {
		index[c.qualified_name] = c.qualified_name
		short_counts[c.name] += 1
	}
	for c in classes {
		if short_counts[c.name] == 1 && c.name not_in index do index[c.name] = c.qualified_name
	}
	project.assoc_index = index
	return index
}

// The class of a base as the code writes it, without the generic arguments:
// `IState<Npc, Context>` is `IState`, `Generic[T]` is `Generic`
// (`core/associations.py::base_name`).
base_name :: proc(base: string) -> string {
	cut := strings.index_any(base, "<[")
	return strings.trim_space(base if cut < 0 else base[:cut])
}

// The project class of a base: by its qualified name, else by a short name
// that only one class has. "" for a base outside the project.
resolve_base :: proc(base: string, project: ^Project) -> string {
	plain := base_name(base)
	index := build_class_index(project)
	if t, ok := index[plain]; ok do return t
	if t, ok := index[last_segment(plain)]; ok do return t
	return ""
}

// (target qualified name, multiplicity) for an attribute type, or ("", "")
// when it does not reference a project class.
resolve_association :: proc(raw_type: string, project: ^Project) -> (target: string, multiplicity: string) {
	candidate := unquote_all(raw_type)
	if candidate == "" do return "", ""

	members := split_generic_args(candidate, '|')
	if len(members) > 1 {
		present: [dynamic]string
		for m in members {
			u := unquote_all(m)
			if u != "None" && u != "null" && u != "undefined" do append(&present, m)
		}
		if len(present) == 1 do return resolve_association(present[0], project)
		return "", ""
	}
	if strings.has_suffix(candidate, "?") do return resolve_association(candidate[:len(candidate) - 1], project)
	if strings.has_suffix(candidate, "[]") || strings.has_suffix(candidate, "[,]") {
		cut := strings.last_index_byte(candidate, '[')
		t, _ := resolve_association(candidate[:cut], project)
		return t, "*" if t != "" else ""
	}
	pairs := [2][2]byte{{'<', '>'}, {'[', ']'}}
	for pair in pairs {
		open, close := pair[0], pair[1]
		at := strings.index_byte(candidate, open)
		if at < 0 || candidate[len(candidate) - 1] != close do continue
		head := strings.trim_space(candidate[:at])
		rest := candidate[at + 1:]
		name := last_segment(head)
		args := split_generic_args(rest[:len(rest) - 1], ',')
		if len(args) == 0 do return "", ""
		is_coll := in_list(COLLECTION_WRAPPERS[:], name)
		if is_coll || in_list(DICTIONARY_HEADS[:], name) {
			inner := args[0] if is_coll else args[len(args) - 1]
			t, _ := resolve_association(inner, project)
			return t, "*" if t != "" else ""
		}
		if name == "Optional" || name == "Union" {
			return resolve_association(strings.join(args[:], " | "), project)
		}
		candidate = head
		break
	}
	index := build_class_index(project)
	if t, ok := index[last_segment(candidate)]; ok && t != "" do return t, ""
	if t, ok := index[candidate]; ok do return t, ""
	return "", ""
}

// Split a generic-argument list (or a `|` union) outside nested <> and [].
split_generic_args :: proc(inner: string, sep: byte) -> [dynamic]string {
	out: [dynamic]string
	depth := 0
	start := 0
	for i in 0 ..< len(inner) {
		c := inner[i]
		if c == '<' || c == '[' {
			depth += 1
		} else if c == '>' || c == ']' {
			depth -= 1
		} else if c == sep && depth == 0 {
			append(&out, inner[start:i])
			start = i + 1
		}
	}
	if start < len(inner) do append(&out, inner[start:])
	return out
}
