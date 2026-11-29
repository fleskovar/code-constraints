// The structural comparator of the `reference-architecture` rule
// (`reference/compare.py`). Unlike the diff it compares field by field, so it
// sees visibility, modifier and class-kind changes.
package reference

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"

Deviation :: struct {
	category:       string,
	qualified_name: string,
	message:        string,
	member:         Maybe(string),
	old:            Maybe(string),
	new:            Maybe(string),
}

compare_to_reference :: proc(reference, current: ^core.Project) -> ([dynamic]Deviation, string) {
	if reference.source_language != current.source_language {
		return {}, fmt.aprintf("cannot compare across languages: %s -> %s", reference.source_language, current.source_language)
	}
	out: [dynamic]Deviation
	ref_keys, cur_keys: [dynamic]string
	ref_by, cur_by: map[string]^core.Class
	for c in core.iter_classes(reference) {
		if c.qualified_name not_in ref_by do append(&ref_keys, c.qualified_name)
		ref_by[c.qualified_name] = c
	}
	for c in core.iter_classes(current) {
		if c.qualified_name not_in cur_by do append(&cur_keys, c.qualified_name)
		cur_by[c.qualified_name] = c
	}
	for qn in cur_keys {
		if ref, ok := ref_by[qn]; ok {
			compare_class(ref, cur_by[qn], &out)
		} else {
			append(&out, Deviation{category = "class-added", qualified_name = qn, message = fmt.aprintf("Class '%s' was added.", qn)})
		}
	}
	for qn in ref_keys {
		if qn not_in cur_by do append(&out, Deviation{category = "class-removed", qualified_name = qn, message = fmt.aprintf("Class '%s' was removed.", qn)})
	}
	slice.stable_sort_by(out[:], proc(a, b: Deviation) -> bool {
		if a.qualified_name != b.qualified_name do return a.qualified_name < b.qualified_name
		am, _ := a.member.?
		bm, _ := b.member.?
		if am != bm do return am < bm
		return a.category < b.category
	})
	return out, ""
}

@(private = "file")
compare_class :: proc(ref, cur: ^core.Class, out: ^[dynamic]Deviation) {
	qn := cur.qualified_name
	if ref.kind != cur.kind {
		append(out, Deviation{category = "class-kind-changed", qualified_name = qn, message = fmt.aprintf("Class '%s' kind changed from %s to %s.", qn, ref.kind, cur.kind), old = ref.kind, new = cur.kind})
	}
	rb := core.sorted_strings(ref.bases[:])
	cb := core.sorted_strings(cur.bases[:])
	if !slice.equal(rb[:], cb[:]) {
		r := strings.join(rb[:], ", ")
		c := strings.join(cb[:], ", ")
		append(out, Deviation{category = "class-bases-changed", qualified_name = qn, message = fmt.aprintf("Class '%s' base classes changed from [%s] to [%s].", qn, r, c), old = r, new = c})
	}
	compare_attributes(qn, ref.attributes[:], cur.attributes[:], out)
	compare_operations(qn, ref.operations[:], cur.operations[:], out)
}

@(private = "file")
Change :: struct {
	desc, old, new: string,
}

@(private = "file")
scalar_bool :: proc(b: bool) -> string {return "True" if b else "False"}

@(private = "file")
scalar_opt :: proc(s: Maybe(string)) -> string {
	v, ok := s.?
	return v if ok else "none"
}

@(private = "file")
add_change :: proc(changes: ^[dynamic]Change, label, old, new: string) {
	if old != new do append(changes, Change{fmt.aprintf("%s %s -> %s", label, old, new), old, new})
}

@(private = "file")
summarize :: proc(changes: []Change) -> (summary, old, new: string) {
	s, o, n: [dynamic]string
	for c in changes {
		append(&s, c.desc)
		append(&o, fmt.aprintf("%s=%s", c.desc, c.old))
		append(&n, fmt.aprintf("%s=%s", c.desc, c.new))
	}
	return strings.join(s[:], "; "), strings.join(o[:], "; "), strings.join(n[:], "; ")
}

@(private = "file")
compare_attributes :: proc(qn: string, ref, cur: []core.Attribute, out: ^[dynamic]Deviation) {
	index :: proc(xs: []core.Attribute) -> ([dynamic]string, map[string]core.Attribute) {
		keys: [dynamic]string
		by: map[string]core.Attribute
		for a in xs {
			if a.name not_in by do append(&keys, a.name)
			by[a.name] = a
		}
		return keys, by
	}
	rk, rb := index(ref)
	ck, cb := index(cur)
	for name in ck {
		a := cb[name]
		r, ok := rb[name]
		if !ok {
			sig := core.attribute_signature(a)
			append(out, Deviation{category = "attribute-added", qualified_name = qn, member = sig, message = fmt.aprintf("Property '%s' was added to '%s'.", sig, qn)})
			continue
		}
		changes: [dynamic]Change
		add_change(&changes, "type", r.type, a.type)
		add_change(&changes, "access level", core.VISIBILITY_NAMES[r.visibility], core.VISIBILITY_NAMES[a.visibility])
		add_change(&changes, "static", scalar_bool(r.is_static), scalar_bool(a.is_static))
		add_change(&changes, "readonly", scalar_bool(r.is_readonly), scalar_bool(a.is_readonly))
		add_change(&changes, "default value", scalar_opt(r.default), scalar_opt(a.default))
		if len(changes) == 0 do continue
		s, o, n := summarize(changes[:])
		append(out, Deviation{category = "attribute-changed", qualified_name = qn, member = core.attribute_signature(a), message = fmt.aprintf("Property '%s' on '%s' changed: %s.", a.name, qn, s), old = o, new = n})
	}
	for name in rk {
		if name in cb do continue
		sig := core.attribute_signature(rb[name])
		append(out, Deviation{category = "attribute-removed", qualified_name = qn, member = sig, message = fmt.aprintf("Property '%s' was removed from '%s'.", sig, qn)})
	}
}

@(private = "file")
group_by_name :: proc(ops: []core.Operation) -> ([dynamic]string, map[string][dynamic]core.Operation) {
	keys: [dynamic]string
	by: map[string][dynamic]core.Operation
	for op in ops {
		if op.name not_in by do append(&keys, op.name)
		list := by[op.name]
		append(&list, op)
		by[op.name] = list
	}
	return keys, by
}

@(private = "file")
compare_operations :: proc(qn: string, ref, cur: []core.Operation, out: ^[dynamic]Deviation) {
	rk, rb := group_by_name(ref)
	ck, cb := group_by_name(cur)
	for name in ck {
		cur_ops := cb[name]
		ref_ops, ok := rb[name]
		if !ok || len(ref_ops) == 0 {
			for op in cur_ops {
				sig := core.operation_signature(op)
				append(out, Deviation{category = "operation-added", qualified_name = qn, member = sig, message = fmt.aprintf("Method '%s' was added to '%s'.", sig, qn)})
			}
			continue
		}
		if len(ref_ops) == 1 && len(cur_ops) == 1 {
			compare_operation_pair(qn, ref_ops[0], cur_ops[0], out)
		} else {
			compare_overloads(qn, ref_ops[:], cur_ops[:], out)
		}
	}
	for name in rk {
		if name in cb do continue
		for op in rb[name] {
			sig := core.operation_signature(op)
			append(out, Deviation{category = "operation-removed", qualified_name = qn, member = sig, message = fmt.aprintf("Method '%s' was removed from '%s'.", sig, qn)})
		}
	}
}

@(private = "file")
compare_overloads :: proc(qn: string, ref_ops, cur_ops: []core.Operation, out: ^[dynamic]Deviation) {
	index :: proc(xs: []core.Operation) -> ([dynamic]string, map[string]core.Operation) {
		keys: [dynamic]string
		by: map[string]core.Operation
		for op in xs {
			sig := core.operation_signature(op)
			if sig not_in by do append(&keys, sig)
			by[sig] = op
		}
		return keys, by
	}
	rk, rb := index(ref_ops)
	ck, cb := index(cur_ops)
	for sig in ck {
		if r, ok := rb[sig]; ok do compare_modifiers(qn, r, cb[sig], out)
		else do append(out, Deviation{category = "operation-added", qualified_name = qn, member = sig, message = fmt.aprintf("Method '%s' was added to '%s'.", sig, qn)})
	}
	for sig in rk {
		if sig not_in cb do append(out, Deviation{category = "operation-removed", qualified_name = qn, member = sig, message = fmt.aprintf("Method '%s' was removed from '%s'.", sig, qn)})
	}
}

@(private = "file")
params_repr :: proc(op: core.Operation) -> string {
	parts: [dynamic]string
	for p in op.parameters {
		s := fmt.aprintf("%s:%s", p.name, p.type)
		if d, ok := p.default.?; ok do s = fmt.aprintf("%s=%s", s, d)
		append(&parts, s)
	}
	return strings.join(parts[:], ", ")
}

@(private = "file")
compare_operation_pair :: proc(qn: string, ref, cur: core.Operation, out: ^[dynamic]Deviation) {
	sig := core.operation_signature(cur)
	rp, cp := params_repr(ref), params_repr(cur)
	if rp != cp {
		append(out, Deviation{category = "operation-signature-changed", qualified_name = qn, member = sig, message = fmt.aprintf("Method '%s' on '%s' signature changed from (%s) to (%s).", cur.name, qn, rp, cp), old = rp, new = cp})
	}
	if ref.return_type != cur.return_type {
		append(out, Deviation{category = "operation-return-type-changed", qualified_name = qn, member = sig, message = fmt.aprintf("Method '%s' on '%s' return type changed from '%s' to '%s'.", cur.name, qn, ref.return_type, cur.return_type), old = ref.return_type, new = cur.return_type})
	}
	compare_modifiers(qn, ref, cur, out)
}

@(private = "file")
compare_modifiers :: proc(qn: string, ref, cur: core.Operation, out: ^[dynamic]Deviation) {
	changes: [dynamic]Change
	add_change(&changes, "access level", core.VISIBILITY_NAMES[ref.visibility], core.VISIBILITY_NAMES[cur.visibility])
	add_change(&changes, "static", scalar_bool(ref.is_static), scalar_bool(cur.is_static))
	add_change(&changes, "abstract", scalar_bool(ref.is_abstract), scalar_bool(cur.is_abstract))
	if len(changes) == 0 do return
	s, o, n := summarize(changes[:])
	append(out, Deviation{category = "operation-modifier-changed", qualified_name = qn, member = core.operation_signature(cur), message = fmt.aprintf("Method '%s' on '%s' modifiers changed: %s.", cur.name, qn, s), old = o, new = n})
}
