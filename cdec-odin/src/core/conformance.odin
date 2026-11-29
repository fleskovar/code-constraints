// Helpers shared by the analyzers and fingerprinters of the languages with no
// classes (Odin, Lua, Julia).
package core

import "core:fmt"
import "core:strings"

Named_Line :: struct {
	name: string,
	line: int,
}

has_rule :: proc(rules: []Rule_Annotation, name: string) -> bool {
	for r in rules do if r.name == name do return true
	return false
}

// `{r.name: r}.get(name)`: the last tag of that name.
last_rule :: proc(rules: []Rule_Annotation, name: string) -> (Rule_Annotation, bool) {
	found: Rule_Annotation
	ok := false
	for r in rules do if r.name == name {found = r;ok = true}
	return found, ok
}

// The shared no-instantiation / factory check of the Odin, Lua and Julia
// analyzers: a type may construct itself.
check_constructions :: proc(built: []Named_Line, owner_qn, owner_name, name, file: string, func_rules, owner_rules: []Rule_Annotation, factory: ^map[string][dynamic]string, tag_word: string, out: ^[dynamic]Finding) {
	noinst, has := last_rule(func_rules, "no-instantiation")
	if !has do noinst, has = last_rule(owner_rules, "no-instantiation")
	allow: [dynamic]string
	if has {
		v, _ := str_map_get(noinst.kwargs, "allow")
		allow = literal_set(v)
	}
	for c in built {
		if c.name == owner_name do continue
		if has && !contains_str(allow[:], c.name) {
			append(out, Finding{rule = "no-instantiation", qualified_name = owner_qn, message = fmt.aprintf("'%s.%s' is tagged %s but constructs '%s'.", owner_qn, name, tag_word, c.name), detail = fmt.aprintf("%s->%s", name, c.name), file = file, line = c.line})
		}
		if designated, ok := factory[c.name]; ok && !contains_str(designated[:], owner_name) {
			sorted := sorted_strings(designated[:])
			allowed := strings.join(sorted[:], ", ") if len(sorted) > 0 else "(none)"
			append(out, Finding{rule = "factory", qualified_name = owner_qn, message = fmt.aprintf("'%s.%s' constructs '%s' outside its designated factory (%s).", owner_qn, name, c.name, allowed), detail = fmt.aprintf("%s->%s", name, c.name), file = file, line = c.line})
		}
	}
}

// Created type name -> the class names designated to construct it.
factory_index :: proc(project: ^Project) -> map[string][dynamic]string {
	idx: map[string][dynamic]string
	for c in iter_classes(project) {
		all: [dynamic]Rule_Annotation
		for r in c.rules do append(&all, r)
		for op in c.operations do for r in op.rules do append(&all, r)
		for r in all {
			if r.name != "factory" do continue
			v, _ := str_map_get(r.kwargs, "creates")
			for created in literal_set(v) {
				list := idx[created]
				if !contains_str(list[:], c.name) do append(&list, c.name)
				idx[created] = list
			}
		}
	}
	return idx
}

// A target for languages whose tags are comments (Odin, Lua): the tag line
// never counts, other comments count when `include_docstrings` is set.
comment_lock_target :: proc(members: []Member, target, kind, file, algo: string, include_docstrings: ^bool, tag_nodes: []Member = nil) -> Lock_Target {
	t := Lock_Target{target = target, kind = kind, algo = algo, file = file, line = start_line(members[0].node)}
	t.digest = digest_members(members, drop_comments, include_docstrings)
	tagged := tag_nodes if tag_nodes != nil else members
	for m in tagged {
		rules := rules_before_node(m.node, m.source)
		merge_lock_params(&t.params, &t.declared, rules[:])
	}
	return t
}

drop_comments :: proc(n: Node, src: string, data: rawptr) -> bool {
	if node_type(n) != "comment" do return false
	if comment_is_rule_tag(n, src) do return true
	return !(cast(^bool)data)^
}
