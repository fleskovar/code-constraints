// The abstraction engine (`code_constraints/abstraction`): the grammar profiles and
// the selectors. Both ports read the same profiles.json, so a profile change needs no
// change here. The selector syntax is in the `_doc` key of that file.
package abstraction

import "core:fmt"
import "core:strconv"
import "core:strings"
import "cdec:core"
import ts "deps:odin-tree-sitter"
import ts_cs "deps:odin-tree-sitter/parsers/c_sharp"
import ts_julia "deps:odin-tree-sitter/parsers/julia"
import ts_lua "deps:odin-tree-sitter/parsers/lua"
import ts_odin "deps:odin-tree-sitter/parsers/odin"
import ts_python "deps:odin-tree-sitter/parsers/python"
import ts_tsx "deps:odin-tree-sitter/parsers/tsx"
import ts_typescript "deps:odin-tree-sitter/parsers/typescript"

PROFILES_JSON :: #load("../../../src/code_constraints/abstraction/profiles.json", string)

Node :: core.Node
Spec :: ^core.Map
Set :: map[string]bool

Profile :: struct {
	lang:              string,
	raw:               Spec,
	functions:         map[string]Spec,
	classes:           map[string]Spec,
	namespaces:        map[string]Spec,
	params:            map[string]Spec,
	elifs:             map[string]Spec,
	cases:             map[string]Spec,
	catches:           map[string]Spec,
	aliases:           map[string]Spec,
	nots:              map[string]Spec,
	binary:            map[string]Spec,
	roles:             map[string][dynamic]Spec,
	roots:             map[string]core.Value,
	member_names:      map[string]core.Value,
	binders:           map[string]core.Value,
	name_from_parent:  map[string]core.Value,
	target_unwrap:     map[string]core.Value,
	expr_bodies:       map[string]core.Value,
	elses:             map[string]core.Value,
	members:           map[string]core.Value,
	erase:             map[string][dynamic]core.Value,
	identifiers:       Set,
	literals:          Set,
	skip:              Set,
	not_statements:    Set,
	punctuation:       Set,
	calls:             Set,
	nested:            Set,
	prebind:           Set,
	parens:            Set,
	fresh:             Set,
	fresh_calls:       Set,
	empty:             Set,
	key_modifiers:     Set,
	shared_modifiers:  Set,
	self_names:        Set,
	method_names:      Set,
	raise_calls:       Set,
	negated_ops:       map[string]string,
	inverse_ops:       map[string]string,
	hints:             map[string]string,
	grammar_suffixes:  [dynamic]string,
	grammar_names:     [dynamic]string,
	skip_dirs:         [dynamic]string,
	skip_names:        [dynamic]string,
	skip_suffixes:     [dynamic]string,
	type_drop:         [dynamic]string,
	module_prefix:     bool,
	docstrings:        bool,
	assign_declares:   bool,
	implicit_return:   bool,
}

@(private = "file")
document: ^core.Map

@(private = "file")
loaded: map[string]^Profile

@(private = "file")
doc :: proc() -> ^core.Map {
	if document == nil {
		v, err := core.json_parse(PROFILES_JSON)
		if err != "" do fmt.panicf("profiles.json: %s", err)
		document = core.as_map(v)
	}
	return document
}

// The languages with a profile, in the order of the file.
languages :: proc() -> [dynamic]string {
	out: [dynamic]string
	for k in doc().keys do if k != "common" && !strings.has_prefix(k, "_") do append(&out, k)
	return out
}

has_profile :: proc(lang: string) -> bool {
	return core.contains_str(languages()[:], lang)
}

// The profile of a language, with `extends` and the common tables merged in.
profile :: proc(lang: string) -> ^Profile {
	if p, ok := loaded[lang]; ok do return p
	d := doc()
	merged := core.new_map()
	own := core.as_map(core.map_get(d, lang) or_else nil)
	parts: [dynamic]^core.Map
	append(&parts, core.as_map(core.map_get(d, "common") or_else nil))
	if base := core.get_str(own, "extends"); base != "" do append(&parts, core.as_map(core.map_get(d, base) or_else nil))
	append(&parts, own)
	for part in parts {
		for k, i in part.keys do if k != "extends" do core.map_set(merged, k, part.values[i])
	}
	p := new(Profile)
	p.lang = lang
	p.raw = merged
	p.functions = spec_table(merged, "functions")
	p.classes = spec_table(merged, "classes")
	p.namespaces = spec_table(merged, "namespaces")
	p.params = spec_table(merged, "params")
	p.elifs = spec_table(merged, "elifs")
	p.cases = spec_table(merged, "cases")
	p.catches = spec_table(merged, "catches")
	p.aliases = spec_table(merged, "as")
	p.nots = spec_table(merged, "not")
	p.binary = spec_table(merged, "binary")
	for table in ([]string{"expressions", "statements"}) {
		m := core.as_map(core.map_get(merged, table) or_else nil)
		if m == nil do continue
		for k, i in m.keys {
			list: [dynamic]Spec
			if entries, is_list := core.as_list(m.values[i]); is_list {
				for e in entries do append(&list, core.as_map(e))
			} else {
				append(&list, core.as_map(m.values[i]))
			}
			p.roles[k] = list
		}
	}
	p.roots = value_table(merged, "roots")
	p.member_names = value_table(merged, "member_names")
	p.binders = value_table(merged, "binders")
	p.name_from_parent = value_table(merged, "name_from_parent")
	p.target_unwrap = value_table(merged, "target_unwrap")
	p.expr_bodies = value_table(merged, "expr_bodies")
	p.elses = value_table(merged, "elses")
	p.members = value_table(merged, "members")
	if m := core.as_map(core.map_get(merged, "erase") or_else nil); m != nil {
		for k, i in m.keys {
			list: [dynamic]core.Value
			if entries, is_list := core.as_list(m.values[i]); is_list do for e in entries do append(&list, e)
			p.erase[k] = list
		}
	}
	p.identifiers = string_set(merged, "identifiers")
	p.literals = string_set(merged, "literals")
	p.skip = string_set(merged, "skip")
	p.not_statements = string_set(merged, "not_statements")
	for k in p.skip do p.not_statements[k] = true
	p.punctuation = string_set(merged, "punctuation")
	p.calls = string_set(merged, "calls")
	p.nested = string_set(merged, "nested")
	p.prebind = string_set(merged, "prebind")
	p.parens = string_set(merged, "parens")
	p.fresh = string_set(merged, "fresh")
	p.fresh_calls = string_set(merged, "fresh_calls")
	p.empty = string_set(merged, "empty")
	p.key_modifiers = string_set(merged, "key_modifiers")
	p.shared_modifiers = string_set(merged, "shared_modifiers")
	p.self_names = string_set(merged, "self_names")
	p.method_names = string_set(merged, "method_names")
	p.raise_calls = string_set(merged, "raise_calls")
	p.negated_ops = string_map(merged, "negated_ops")
	p.inverse_ops = string_map(merged, "inverse_ops")
	p.hints = string_map(merged, "hints")
	if g := core.as_map(core.map_get(merged, "grammar") or_else nil); g != nil {
		for k, i in g.keys {
			append(&p.grammar_suffixes, k)
			append(&p.grammar_names, core.value_str(g.values[i]))
		}
	}
	p.skip_dirs = core.get_str_list(merged, "skip_dirs")
	p.skip_names = core.get_str_list(merged, "skip_names")
	p.skip_suffixes = core.get_str_list(merged, "skip_suffixes")
	p.type_drop = core.get_str_list(merged, "type_drop")
	p.module_prefix = core.get_bool(merged, "module_prefix")
	p.docstrings = core.get_bool(merged, "docstrings")
	p.assign_declares = core.get_bool(merged, "assign_declares")
	p.implicit_return = core.get_bool(merged, "implicit_return")
	loaded[lang] = p
	return p
}

@(private = "file")
spec_table :: proc(m: ^core.Map, key: string) -> map[string]Spec {
	out: map[string]Spec
	t := core.as_map(core.map_get(m, key) or_else nil)
	if t != nil do for k, i in t.keys do out[k] = core.as_map(t.values[i])
	return out
}

@(private = "file")
value_table :: proc(m: ^core.Map, key: string) -> map[string]core.Value {
	out: map[string]core.Value
	t := core.as_map(core.map_get(m, key) or_else nil)
	if t != nil do for k, i in t.keys do out[k] = t.values[i]
	return out
}

@(private = "file")
string_set :: proc(m: ^core.Map, key: string) -> Set {
	out: Set
	for s in core.get_str_list(m, key) do out[s] = true
	return out
}

@(private = "file")
string_map :: proc(m: ^core.Map, key: string) -> map[string]string {
	out: map[string]string
	t := core.as_map(core.map_get(m, key) or_else nil)
	if t != nil do for k, i in t.keys do out[k] = core.value_str(t.values[i])
	return out
}

grammar_language :: proc(name: string) -> ts.Language {
	switch name {
	case "python":
		return ts_python.tree_sitter_python()
	case "csharp":
		return ts_cs.tree_sitter_c_sharp()
	case "tsx":
		return ts_tsx.tree_sitter_tsx()
	case "odin":
		return ts_odin.tree_sitter_odin()
	case "lua":
		return ts_lua.tree_sitter_lua()
	case "julia":
		return ts_julia.tree_sitter_julia()
	}
	return ts_typescript.tree_sitter_typescript()
}

// ---------- one parsed file ----------

// A parsed file: the nodes of one tree, the text they slice, and the profile.
Doc :: struct {
	p:    ^Profile,
	src:  string,
	root: Node,
	rel:  string,
	mod:  string,
}

Key :: struct {
	s, e: int,
	t:    string,
}

key_of :: proc(n: Node) -> Key {
	return Key{core.start_byte(n), core.end_byte(n), core.node_type(n)}
}

text :: proc(d: ^Doc, n: Node) -> string {return core.node_text(n, d.src)}

ntype :: proc(n: Node) -> string {return core.node_type(n)}

children_of :: proc(n: Node) -> [dynamic]Node {return core.children(n)}

named_of :: proc(n: Node) -> [dynamic]Node {return core.named_children(n)}

// ---------- selectors ----------

select :: proc(d: ^Doc, node: Node, sel: core.Value) -> [dynamic]Node {
	out: [dynamic]Node
	if core.node_is_null(node) do return out
	steps: [dynamic]string
	switch v in sel {
	case string:
		if v == "" do return out
		append(&steps, v)
	case core.List:
		for s in v do append(&steps, core.value_str(s))
	case core.Null, bool, i64, f64, ^core.Map:
		return out
	}
	if len(steps) == 0 do return out
	current: [dynamic]Node
	append(&current, node)
	for step in steps {
		next: [dynamic]Node
		if strings.has_prefix(step, "[") && strings.has_suffix(step, "]") {
			i, _ := strconv.parse_int(step[1:len(step) - 1])
			if i < 0 do i += len(current)
			if i >= 0 && i < len(current) do append(&next, current[i])
		} else if strings.has_prefix(step, "?") {
			types := strings.split(step[1:], ",")
			for n in current do if core.contains_str(types, ntype(n)) do append(&next, n)
		} else {
			for n in current do for m in step_nodes(d, n, step) do append(&next, m)
		}
		current = next
	}
	return current
}

@(private = "file")
step_nodes :: proc(d: ^Doc, node: Node, step: string) -> [dynamic]Node {
	out: [dynamic]Node
	if strings.contains(step, "|") {
		for alternative in strings.split(step, "|") {
			found := step_nodes(d, node, alternative)
			if len(found) > 0 do return found
		}
		return out
	}
	switch {
	case step == ".":
		append(&out, node)
	case step == "*":
		return named_of(node)
	case strings.has_prefix(step, "#"):
		i, _ := strconv.parse_int(step[1:])
		n := core.named_child_count(node)
		if i < 0 do i += n
		if i >= 0 && i < n do append(&out, core.named_child(node, i))
	case strings.has_prefix(step, "@"):
		types := strings.split(step[1:], ",")
		for c in children_of(node) do if core.contains_str(types, ntype(c)) do append(&out, c)
	case step[0] == '<' || step[0] == '>':
		stops := strings.fields(step[1:])
		kids := children_of(node)
		at := -1
		for c, i in kids {
			if core.contains_str(stops, ntype(c)) {
				at = i
				break
			}
		}
		if at < 0 do return out
		part := kids[:at] if step[0] == '<' else kids[at + 1:]
		for c in part do if core.is_named(c) do append(&out, c)
	case strings.has_prefix(step, "~"):
		fields := strings.split(step[1:], ",") if len(step) > 1 else nil
		for c, i in children_of(node) {
			if !core.is_named(c) || d.p.not_statements[ntype(c)] do continue
			name := core.child_field_name(node, i)
			if name != "" && core.contains_str(fields, name) do continue
			append(&out, c)
		}
	case strings.has_prefix(step, "**"):
		wanted := step[2:]
		stack: [dynamic]Node
		kids := children_of(node)
		#reverse for c in kids do append(&stack, c)
		for len(stack) > 0 {
			current := pop(&stack)
			if ntype(current) == wanted {
				append(&out, current)
				return out
			}
			inner := children_of(current)
			#reverse for c in inner do append(&stack, c)
		}
	case:
		for c, i in children_of(node) {
			if core.is_named(c) && core.child_field_name(node, i) == step do append(&out, c)
		}
	}
	return out
}

first :: proc(d: ^Doc, node: Node, sel: core.Value) -> (Node, bool) {
	found := select(d, node, sel)
	if len(found) == 0 do return {}, false
	return found[0], true
}

spec_value :: proc(spec: Spec, key: string) -> core.Value {
	v, _ := core.map_get(spec, key)
	return v
}

// The first role of the node whose `when` selector selects a node.
role_of :: proc(d: ^Doc, node: Node) -> Spec {
	if core.node_is_null(node) do return nil
	specs, ok := d.p.roles[ntype(node)]
	if !ok do return nil
	for spec in specs {
		if !core.map_has(spec, "when") || len(select(d, node, spec_value(spec, "when"))) > 0 do return spec
	}
	return nil
}

role_name :: proc(d: ^Doc, node: Node) -> string {
	return core.get_str(role_of(d, node), "role")
}

function_spec :: proc(d: ^Doc, node: Node) -> Spec {
	spec, ok := d.p.functions[ntype(node)]
	if !ok do return nil
	if core.map_has(spec, "when") && len(select(d, node, spec_value(spec, "when"))) == 0 do return nil
	return spec
}
