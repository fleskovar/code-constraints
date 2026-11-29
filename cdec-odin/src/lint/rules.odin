// The rule types of `rules.yaml` (`lint/rules/*.py`). One `Rule` per entry;
// `check_rule` dispatches on its type name.
package lint

import "core:fmt"
import "core:os"
import "core:slice"
import "core:strconv"
import "core:strings"
import "core:text/regex"
import "cdec:abstraction"
import "cdec:core"
import "cdec:langs"
import "cdec:lock"
import "cdec:reference"

Severity :: enum {
	Error,
	Warning,
	Off,
}

SEVERITY_NAMES := [Severity]string {
	.Error   = "error",
	.Warning = "warning",
	.Off     = "off",
}

Rule :: struct {
	rule_id:   string,
	type_name: string,
	severity:  Severity,
	scope:     string, // diff | snapshot
	message:   string,
	ignore:    [dynamic]string,
	options:   ^core.Map,
}

Violation :: struct {
	rule_id:        string,
	severity:       Severity,
	qualified_name: string,
	message:        string,
	location:       Maybe(core.Source_Location),
	signature:      string,
	key_engine:     string, // check | enforce | lock | reference
	key_rule:       string, // "" = rule_id
	waivable:       bool,
}

violation_key :: proc(v: Violation) -> string {
	return core.make_key(v.key_engine, v.key_rule if v.key_rule != "" else v.rule_id, v.qualified_name, v.signature)
}

Rule_Type :: struct {
	name:           string,
	default_scope:  string,
	auto_accept:    bool, // records a baseline of its own
	reads_source:   bool,
	summary:        string,
}

RULE_TYPES :: []Rule_Type {
	{"abstraction-candidates", "snapshot", false, true, "Options:"},
	{"dangling-classes", "snapshot", false, false, "A class is \"dangling\" when no other project class references it"},
	{"forbidden-package-references", "snapshot", false, false, "Options:"},
	{"forbidden-references", "snapshot", false, false, "Options:"},
	{"frozen-members", "diff", false, false, "Options:"},
	{"frozen-rules", "diff", false, false, "Options:"},
	{"implementation-locks", "snapshot", true, true, "Options:"},
	{"layer-dependencies", "snapshot", false, false, "Options:"},
	{"max-class-fanout", "snapshot", false, false, "Options:"},
	{"new-class-constraints", "diff", false, false, "A new class must extend an approved base and obey the constraints of its language."},
	{"no-cyclic-package-dependencies", "snapshot", false, false, "No options. Walks the derived package-edge graph and reports every"},
	{"no-new-classes", "diff", false, false, ""},
	{"no-removed-classes", "diff", false, false, ""},
	{"reference-architecture", "snapshot", true, true, "Options:"},
	{"subclass-naming", "snapshot", false, false, "Options:"},
	{"tag-conformance", "snapshot", false, true, "Options:"},
}

rule_type :: proc(name: string) -> (Rule_Type, bool) {
	for t in RULE_TYPES do if t.name == name do return t, true
	return {}, false
}

known_rule_types :: proc() -> [dynamic]string {
	out: [dynamic]string
	for t in RULE_TYPES do append(&out, t.name)
	slice.sort(out[:])
	return out
}

// The key engines a rule type reports under (`waivers/collect.py::_engines_of`).
rule_engines :: proc(type_name: string) -> string {
	switch type_name {
	case "tag-conformance":
		return "enforce"
	case "implementation-locks":
		return "lock"
	case "reference-architecture":
		return "reference"
	}
	return "check"
}

// ---------- context ----------

Context :: struct {
	project:        ^core.Project,
	has_diff:       bool,
	source:         string, // "" when the subject is a model, not a tree
	language:       string,
	config_dir:     string,
	reference_path: string,
	class_keys:     [dynamic]string,
	class_by_qn:    map[string]^core.Class,
	class_to_pkg:   map[string]string,
	base_keys:      [dynamic]string,
	baseline_by_qn: map[string]^core.Class,
	outgoing:       map[string][dynamic]string, // sorted, deduped
	incoming:       map[string][dynamic]string,
	pkg_keys:       [dynamic]string,
	outgoing_pkg:   map[string][dynamic]string,
}

@(private = "file")
add_unique :: proc(m: ^map[string][dynamic]string, key, value: string) {
	list := m[key]
	if !core.contains_str(list[:], value) do append(&list, value)
	m[key] = list
}

build_context :: proc(project: ^core.Project, has_diff: bool, baseline: ^core.Project, source, language, config_dir, reference_path: string) -> ^Context {
	ctx := new(Context)
	ctx^ = Context{project = project, has_diff = has_diff, source = source, language = language, config_dir = config_dir, reference_path = reference_path}
	classes := core.iter_classes(project)
	for c in classes {
		if c.qualified_name not_in ctx.class_by_qn do append(&ctx.class_keys, c.qualified_name)
		ctx.class_by_qn[c.qualified_name] = c
	}
	if baseline != nil {
		for c in core.iter_classes(baseline) {
			if c.qualified_name not_in ctx.baseline_by_qn do append(&ctx.base_keys, c.qualified_name)
			ctx.baseline_by_qn[c.qualified_name] = c
		}
	}
	for p in core.all_packages(project) do for c in p.classes do ctx.class_to_pkg[c.qualified_name] = p.qualified_name
	src_order: [dynamic]string
	for c in classes {
		if c.status == .Removed do continue
		out: [dynamic]string
		add := proc(out: ^[dynamic]string, qn: string) {if qn != "" && !core.contains_str(out[:], qn) do append(out, qn)}
		for a in c.attributes {
			if a.status == .Removed do continue
			t, _ := core.resolve_association(a.type, project)
			add(&out, t)
		}
		for op in c.operations {
			if op.status == .Removed do continue
			t, _ := core.resolve_association(op.return_type, project)
			add(&out, t)
			for p in op.parameters {
				pt, _ := core.resolve_association(p.type, project)
				add(&out, pt)
			}
		}
		for d in c.dependencies {
			t, _ := core.resolve_association(d, project)
			add(&out, t)
		}
		for b in c.bases {
			if b in ctx.class_by_qn {
				add(&out, b)
				continue
			}
			short := core.last_segment(b)
			for qn in ctx.class_keys {
				if core.last_segment(qn) == short {
					add(&out, qn)
					break
				}
			}
		}
		slice.sort(out[:])
		if c.qualified_name not_in ctx.outgoing do append(&src_order, c.qualified_name)
		ctx.outgoing[c.qualified_name] = out
		for t in out do add_unique(&ctx.incoming, t, c.qualified_name)
	}
	for src in src_order {
		src_pkg, ok := ctx.class_to_pkg[src]
		if !ok do continue
		if src_pkg not_in ctx.outgoing_pkg {
			append(&ctx.pkg_keys, src_pkg)
			ctx.outgoing_pkg[src_pkg] = {}
		}
		for t in ctx.outgoing[src] {
			tp, has := ctx.class_to_pkg[t]
			if !has || tp == src_pkg do continue
			add_unique(&ctx.outgoing_pkg, src_pkg, tp)
		}
	}
	for k in ctx.pkg_keys {
		list := ctx.outgoing_pkg[k]
		slice.sort(list[:])
	}
	return ctx
}

// ---------- helpers ----------

is_ignored :: proc(r: Rule, qn: string) -> bool {return core.match_any_glob(qn, r.ignore[:])}

// `message_template.format(**fields)`, or "" without a template.
message_for :: proc(r: Rule, keys: []string, values: []string) -> string {
	if r.message == "" do return ""
	return core.format_template(r.message, keys, values)
}

@(private = "file")
emit :: proc(out: ^[dynamic]Violation, r: Rule, qn, message: string, location: Maybe(core.Source_Location) = nil, signature := "") {
	append(out, Violation{rule_id = r.rule_id, severity = r.severity, qualified_name = qn, message = message if message != "" else r.message, location = location, signature = signature, key_engine = "check", waivable = true})
}

@(private = "file")
pick :: proc(custom, fallback: string) -> string {return custom if custom != "" else fallback}

opt_globs :: proc(r: Rule, key: string, default: []string = nil) -> [dynamic]string {
	v, ok := core.map_get(r.options, key)
	if !ok || !core.truthy(v) {
		out: [dynamic]string
		for d in default do append(&out, d)
		return out
	}
	return core.value_list_of_str(v)
}

// The bases of a class, direct or through project classes, as (text, class).
Ancestor :: struct {
	base:   string,
	parent: ^core.Class,
}

ancestors :: proc(cls: ^core.Class, ctx: ^Context) -> [dynamic]Ancestor {
	out: [dynamic]Ancestor
	stack: [dynamic]string
	for b in cls.bases do append(&stack, b)
	seen: map[string]bool
	for len(stack) > 0 {
		base := pop(&stack)
		if base in seen do continue
		seen[base] = true
		parent := ctx.class_by_qn[base] if base in ctx.class_by_qn else nil
		if parent == nil {
			simple := short_name(base)
			for qn in ctx.class_keys {
				if core.last_segment(qn) == simple {
					parent = ctx.class_by_qn[qn]
					break
				}
			}
		}
		append(&out, Ancestor{base, parent})
		if parent != nil do for b in parent.bases do append(&stack, b)
	}
	return out
}

// `app.repos.Repository<Order>` -> `Repository`.
short_name :: proc(t: string) -> string {
	s := t
	if lt := strings.index_byte(s, '<'); lt >= 0 do s = s[:lt]
	return core.last_segment(s)
}

// For `scope: diff` on a snapshot rule: only added or changed classes count.
@(private = "file")
diff_skips :: proc(r: Rule, ctx: ^Context, c: ^core.Class) -> bool {
	return r.scope == "diff" && ctx.has_diff && c.status != .Added && c.status != .Changed
}

// Python `repr()` of a str or a list of str option.
@(private = "file")
option_repr :: proc(v: core.Value) -> string {
	if l, ok := v.(core.List); ok {
		parts: [dynamic]string
		for x in l do append(&parts, core.py_repr(core.value_str(x)))
		return fmt.aprintf("[%s]", strings.join(parts[:], ", "))
	}
	return core.py_repr(core.value_str(v))
}

// ---------- validation at load time ----------

LANGUAGE_OPTIONS :: [][2]string{{"csharp", "require_modifiers"}, {"csharp", "forbid_modifiers"}, {"python", "require_metaclass"}, {"python", "forbid_metaclass"}}

validate_options :: proc(r: Rule) -> string {
	if r.type_name != "new-class-constraints" do return ""
	for key, i in r.options.keys {
		if key == "bases" do continue
		if key != "csharp" && key != "python" {
			owner := ""
			for pair in LANGUAGE_OPTIONS do if pair[1] == key do owner = pair[0]
			hint := fmt.aprintf("put it in a '%s:' block", owner) if owner != "" else "the options are 'bases' and the blocks csharp, python"
			return fmt.aprintf("unknown option %s; %s", core.py_repr(key), hint)
		}
		block := core.as_map(r.options.values[i])
		if block == nil do return fmt.aprintf("'%s' must be a mapping", key)
		allowed: [dynamic]string
		for pair in LANGUAGE_OPTIONS do if pair[0] == key do append(&allowed, pair[1])
		unknown: [dynamic]string
		for k in block.keys do if !core.contains_str(allowed[:], k) do append(&unknown, k)
		if len(unknown) > 0 {
			slice.sort(unknown[:])
			return fmt.aprintf("unknown option %s in '%s'; it accepts %s", core.py_repr(unknown[0]), key, strings.join(allowed[:], ", "))
		}
	}
	return ""
}

// ---------- checks ----------

// Run one rule. A non-empty `skipped` is the reason the rule could not run.
check_rule :: proc(r: Rule, ctx: ^Context) -> (out: [dynamic]Violation, skipped: string) {
	switch r.type_name {
	case "no-new-classes", "no-removed-classes":
		if !ctx.has_diff do return
		want := core.Diff_Status.Added if r.type_name == "no-new-classes" else core.Diff_Status.Removed
		for c in core.iter_classes(ctx.project) {
			if c.status != want || is_ignored(r, c.qualified_name) do continue
			qn := c.qualified_name
			fallback := fmt.aprintf("New class '%s' was added.", qn) if want == .Added else fmt.aprintf("Class '%s' was removed.", qn)
			emit(&out, r, qn, pick(message_for(r, {"qualified_name"}, {qn}), fallback), c.location)
		}
	case "dangling-classes":
		entry_points := opt_globs(r, "entry_points")
		framework := opt_globs(r, "framework_bases", {"MonoBehaviour", "ScriptableObject", "NetworkBehaviour", "StateMachineBehaviour", "Editor", "EditorWindow", "PropertyDrawer", "ScriptableWizard"})
		for c in core.iter_classes(ctx.project) {
			qn := c.qualified_name
			if is_ignored(r, qn) || diff_skips(r, ctx, c) || c.status == .Removed do continue
			if core.match_any_glob(qn, entry_points[:]) || core.match_any_glob(c.name, entry_points[:]) do continue
			derives := false
			for a in ancestors(c, ctx) do if core.contains_str(framework[:], short_name(a.base)) do derives = true
			if derives do continue
			referenced := false
			for ref in ctx.incoming[qn] do if ref != qn do referenced = true
			if !referenced do emit(&out, r, qn, pick(message_for(r, {"qualified_name"}, {qn}), fmt.aprintf("Class '%s' has no incoming references (dangling).", qn)), c.location)
		}
	case "forbidden-references":
		from := opt_globs(r, "from")
		to := opt_globs(r, "to")
		if len(from) == 0 || len(to) == 0 do return
		for c in core.iter_classes(ctx.project) {
			src := c.qualified_name
			if c.status == .Removed || is_ignored(r, src) || !core.match_any_glob(src, from[:]) || diff_skips(r, ctx, c) do continue
			for tgt in ctx.outgoing[src] {
				if is_ignored(r, tgt) || !core.match_any_glob(tgt, to[:]) do continue
				emit(&out, r, src, pick(message_for(r, {"qualified_name", "source", "target"}, {src, src, tgt}), fmt.aprintf("'%s' is not allowed to reference '%s'.", src, tgt)), c.location, fmt.aprintf("->%s", tgt))
			}
		}
	case "forbidden-package-references":
		from := opt_globs(r, "from")
		to := opt_globs(r, "to")
		if len(from) == 0 || len(to) == 0 do return
		for src in ctx.pkg_keys {
			if is_ignored(r, src) || !core.match_any_glob(src, from[:]) do continue
			for tgt in ctx.outgoing_pkg[src] {
				if tgt == src || is_ignored(r, tgt) || !core.match_any_glob(tgt, to[:]) do continue
				emit(&out, r, src, pick(message_for(r, {"qualified_name", "source", "target"}, {src, src, tgt}), fmt.aprintf("Package '%s' is not allowed to reference package '%s'.", src, tgt)), nil, fmt.aprintf("->%s", tgt))
			}
		}
	case "no-cyclic-package-dependencies":
		check_cycles(r, ctx, &out)
	case "frozen-members":
		if !ctx.has_diff do return
		classes := opt_globs(r, "classes", {"*"})
		members := opt_globs(r, "members", {"*"})
		kinds := opt_globs(r, "kinds", {"attribute", "operation"})
		action :: proc(s: core.Diff_Status) -> string {return core.DIFF_STATUS_NAMES[s]}
		for c in core.iter_classes(ctx.project) {
			qn := c.qualified_name
			if is_ignored(r, qn) || !core.match_any_glob(qn, classes[:]) do continue
			report :: proc(out: ^[dynamic]Violation, r: Rule, c: ^core.Class, kind, name, sig: string, status: core.Diff_Status, members: []string) {
				if status == .Unchanged do return
				if !(core.match_any_glob(name, members) || core.match_any_glob(sig, members)) do return
				act := core.DIFF_STATUS_NAMES[status]
				capital := strings.concatenate({strings.to_upper(kind[:1]), kind[1:]})
				msg := pick(message_for(r, {"qualified_name", "member", "kind", "action"}, {c.qualified_name, sig, kind, act}), fmt.aprintf("%s '%s' on '%s' was %s.", capital, sig, c.qualified_name, act))
				emit(out, r, c.qualified_name, msg, c.location, fmt.aprintf("%s:%s", kind, sig))
			}
			if core.contains_str(kinds[:], "attribute") do for a in c.attributes do report(&out, r, c, "attribute", a.name, core.attribute_signature(a), a.status, members[:])
			if core.contains_str(kinds[:], "operation") do for o in c.operations do report(&out, r, c, "operation", o.name, core.operation_signature(o), o.status, members[:])
			_ = action
		}
	case "frozen-rules":
		if !ctx.has_diff do return
		classes := opt_globs(r, "classes", {"*"})
		for qn in ctx.base_keys {
			if is_ignored(r, qn) || !core.match_any_glob(qn, classes[:]) do continue
			cur, ok := ctx.class_by_qn[qn]
			if !ok do continue
			base := ctx.baseline_by_qn[qn]
			frozen_element(&out, r, qn, "", base.rules[:], cur.rules[:], cur.location)
			for bop in base.operations {
				if len(bop.rules) == 0 do continue
				sig := core.operation_signature(bop)
				found := false
				cur_op: core.Operation
				for o in cur.operations do if core.operation_signature(o) == sig {cur_op = o;found = true}
				if !found do continue
				frozen_element(&out, r, qn, fmt.aprintf("operation:%s", sig), bop.rules[:], cur_op.rules[:], cur.location)
			}
		}
	case "layer-dependencies":
		check_layers(r, ctx, &out)
	case "max-class-fanout":
		limit := 10
		if lv, ok := core.map_get(r.options, "limit"); ok {
			n, is_int := strconv.parse_int(core.value_str(lv))
			if !is_int do return {}, fmt.aprintf("max-class-fanout: 'limit' must be an integer: %s", core.value_str(lv))
			limit = n
		}
		for c in core.iter_classes(ctx.project) {
			qn := c.qualified_name
			if c.status == .Removed || is_ignored(r, qn) || diff_skips(r, ctx, c) do continue
			fanout := len(ctx.outgoing[qn])
			if fanout <= limit do continue
			fs, ls := fmt.aprintf("%d", fanout), fmt.aprintf("%d", limit)
			emit(&out, r, qn, pick(message_for(r, {"qualified_name", "fanout", "limit"}, {qn, fs, ls}), fmt.aprintf("Class '%s' has fanout %d (limit: %d).", qn, fanout, limit)), c.location)
		}
	case "subclass-naming":
		bv, has_base := core.map_get(r.options, "base")
		pattern := core.get_str(r.options, "name_pattern")
		if !has_base || !core.truthy(bv) || pattern == "" do return
		re, rerr := regex.create(fmt.aprintf("^(?:%s)$", pattern))
		if rerr != nil do return {}, fmt.aprintf("subclass-naming: invalid name_pattern regex %s", core.py_repr(pattern))
		base_globs := core.value_list_of_str(bv)
		base_repr := option_repr(bv)
		for c in core.iter_classes(ctx.project) {
			if c.status == .Removed || is_ignored(r, c.qualified_name) || diff_skips(r, ctx, c) do continue
			matched := false
			for b in c.bases do if core.match_any_glob(b, base_globs[:]) || core.match_any_glob(core.last_segment(b), base_globs[:]) do matched = true
			if !matched do continue
			if _, ok := regex.match(re, c.name); ok do continue
			qn := c.qualified_name
			emit(&out, r, qn, pick(message_for(r, {"qualified_name", "name", "base", "pattern"}, {qn, c.name, core.value_str(bv), pattern}), fmt.aprintf("Class '%s' inherits from %s but its name does not match /%s/.", qn, base_repr, pattern)), c.location)
		}
	case "new-class-constraints":
		return check_new_class(r, ctx)
	case "tag-conformance":
		return check_tag_conformance(r, ctx)
	case "abstraction-candidates":
		return check_abstractions(r, ctx)
	case "implementation-locks":
		return check_locks(r, ctx)
	case "reference-architecture":
		return check_reference(r, ctx)
	}
	return
}

@(private = "file")
frozen_element :: proc(out: ^[dynamic]Violation, r: Rule, qn, signature: string, base, cur: []core.Rule_Annotation, location: Maybe(core.Source_Location)) {
	where_ := signature[strings.index_byte(signature, ':') + 1:] if signature != "" else qn
	for br in base {
		if core.rules_contain(cur, br) do continue
		same_name := false
		for c in cur do if c.name == br.name do same_name = true
		action := "weakened" if same_name else "removed"
		detail := fmt.aprintf("architectural tag @%s on '%s' was weakened (params changed from the baseline).", br.name, where_) if same_name else fmt.aprintf("architectural tag @%s on '%s' was removed.", br.name, where_)
		sig := fmt.aprintf("%s|@%s", signature if signature != "" else "class", br.name)
		emit(out, r, qn, pick(message_for(r, {"qualified_name", "rule", "member", "action"}, {qn, br.name, where_, action}), detail), location, sig)
	}
}

@(private = "file")
check_cycles :: proc(r: Rule, ctx: ^Context, out: ^[dynamic]Violation) {
	graph: map[string][dynamic]string
	for k in ctx.pkg_keys {
		list: [dynamic]string
		for t in ctx.outgoing_pkg[k] do if t != k do append(&list, t)
		graph[k] = list
	}
	cycles: [dynamic][dynamic]string
	blocked: map[string]bool
	stack: [dynamic]string
	dfs :: proc(node, start: string, graph: ^map[string][dynamic]string, blocked: ^map[string]bool, stack: ^[dynamic]string, cycles: ^[dynamic][dynamic]string) -> bool {
		found := false
		append(stack, node)
		blocked[node] = true
		for nb in graph[node] {
			if nb == start {
				c: [dynamic]string
				for s in stack do append(&c, s)
				append(cycles, c)
				found = true
			} else if nb not_in blocked {
				if dfs(nb, start, graph, blocked, stack, cycles) do found = true
			}
		}
		pop(stack)
		if found do delete_key(blocked, node)
		return found
	}
	for start in ctx.pkg_keys {
		clear(&blocked)
		dfs(start, start, &graph, &blocked, &stack, &cycles)
	}
	reported: map[string]bool
	for cycle in cycles {
		min_idx := 0
		for x, i in cycle do if x < cycle[min_idx] do min_idx = i
		norm: [dynamic]string
		for x in cycle[min_idx:] do append(&norm, x)
		for x in cycle[:min_idx] do append(&norm, x)
		key := strings.join(norm[:], "\x00")
		if key in reported do continue
		reported[key] = true
		head := norm[0]
		if is_ignored(r, head) do continue
		append(&norm, head)
		chain := strings.join(norm[:], " -> ")
		emit(out, r, head, pick(message_for(r, {"cycle"}, {chain}), fmt.aprintf("Cyclic package dependency: %s.", chain)), nil, chain)
	}
}

// A dotted layer is a sub-layer: `within("a.b", "a")`.
within :: proc(layer, scope: string) -> bool {
	return layer == scope || strings.has_prefix(layer, strings.concatenate({scope, "."}))
}

@(private = "file")
layer_of :: proc(c: ^core.Class) -> (string, bool) {
	for r in c.rules {
		if r.name == "layer" && len(r.args) > 0 do return strings.trim(strings.trim_space(r.args[0]), "'\""), true
	}
	return "", false
}

@(private = "file")
check_layers :: proc(r: Rule, ctx: ^Context, out: ^[dynamic]Violation) {
	av, _ := core.map_get(r.options, "allow")
	allow_map := core.as_map(av)
	if allow_map == nil || len(allow_map.keys) == 0 do return
	layer_by_qn: map[string]string
	for c in core.iter_classes(ctx.project) {
		if c.status == .Removed do continue
		if l, ok := layer_of(c); ok do layer_by_qn[c.qualified_name] = l
	}
	for c in core.iter_classes(ctx.project) {
		if c.status == .Removed do continue
		src := c.qualified_name
		if is_ignored(r, src) do continue
		src_layer, has := layer_by_qn[src]
		if !has do continue
		key := ""
		for k in allow_map.keys do if within(src_layer, k) && len(k) > len(key) do key = k
		if key == "" do continue
		allowed_v, _ := core.map_get(allow_map, key)
		allowed := core.value_list_of_str(allowed_v)
		for tgt in ctx.outgoing[src] {
			if is_ignored(r, tgt) do continue
			tl, tok := layer_by_qn[tgt]
			if !tok || within(tl, key) do continue
			ok := false
			for a in allowed do if within(tl, a) do ok = true
			if ok do continue
			via := "" if key == src_layer else fmt.aprintf(" (the rule of '%s')", key)
			emit(out, r, src, pick(message_for(r, {"qualified_name", "source", "target", "source_layer", "target_layer", "rule_layer"}, {src, src, tgt, src_layer, tl, key}), fmt.aprintf("layer '%s'%s may not depend on layer '%s' ('%s' -> '%s').", src_layer, via, tl, src, tgt)), c.location, fmt.aprintf("%s->%s:%s", src_layer, tl, tgt))
		}
	}
}

@(private = "file")
check_new_class :: proc(r: Rule, ctx: ^Context) -> (out: [dynamic]Violation, skipped: string) {
	language := ctx.project.source_language
	bases := opt_globs(r, "bases")
	bv, _ := core.map_get(r.options, language)
	block := core.as_map(bv)
	specific: map[string][dynamic]string
	if block != nil {
		for k, i in block.keys {
			g := core.value_list_of_str(block.values[i])
			if len(g) > 0 do specific[k] = g
		}
	}
	if len(bases) == 0 && len(specific) == 0 {
		return {}, fmt.aprintf("no constraint applies to %s: the entry has no 'bases' and no '%s' block", language, language)
	}
	names_match :: proc(t: string, globs: []string) -> bool {
		return core.match_any_glob(t, globs) || core.match_any_glob(short_name(t), globs)
	}
	for c in core.iter_classes(ctx.project) {
		if c.status == .Removed || is_ignored(r, c.qualified_name) do continue
		if r.scope == "diff" && c.status != .Added do continue
		Failure :: struct {
			sig, reason: string,
		}
		fails: [dynamic]Failure
		if len(bases) > 0 {
			extends := false
			for a in ancestors(c, ctx) {
				if names_match(a.base, bases[:]) || (a.parent != nil && core.match_any_glob(a.parent.qualified_name, bases[:])) do extends = true
			}
			if !extends do append(&fails, Failure{"bases", fmt.aprintf("does not inherit from an approved base (%s)", strings.join(bases[:], ", "))})
		}
		for g in specific["require_modifiers"] {
			has := false
			for m in c.modifiers do if core.match_any_glob(m, {g}) do has = true
			if !has do append(&fails, Failure{fmt.aprintf("require:%s", g), fmt.aprintf("does not have the required modifier '%s'", g)})
		}
		for g in specific["forbid_modifiers"] {
			for m in c.modifiers {
				if core.match_any_glob(m, {g}) {
					append(&fails, Failure{fmt.aprintf("forbid:%s", g), fmt.aprintf("has the forbidden modifier '%s'", m)})
					break
				}
			}
		}
		metaclass, has_meta := "", false
		for m in c.modifiers {
			if strings.has_prefix(m, "metaclass=") {
				metaclass, has_meta = m[len("metaclass="):], true
				break
			}
		}
		if req, ok := specific["require_metaclass"]; ok && !(has_meta && names_match(metaclass, req[:])) {
			append(&fails, Failure{"require_metaclass", fmt.aprintf("does not declare an approved metaclass (%s)", strings.join(req[:], ", "))})
		}
		if forb, ok := specific["forbid_metaclass"]; ok && has_meta && names_match(metaclass, forb[:]) {
			append(&fails, Failure{"forbid_metaclass", fmt.aprintf("declares the forbidden metaclass '%s'", metaclass)})
		}
		for f in fails {
			qn := c.qualified_name
			emit(&out, r, qn, pick(message_for(r, {"qualified_name", "name", "reason"}, {qn, c.name, f.reason}), fmt.aprintf("Class '%s' %s.", qn, f.reason)), c.location, f.sig)
		}
	}
	return out, ""
}

// ---------- the adapters of the other engines ----------

@(private = "file")
check_tag_conformance :: proc(r: Rule, ctx: ^Context) -> (out: [dynamic]Violation, skipped: string) {
	if ctx.source == "" || ctx.language == "" do return {}, "no source tree resolved"
	if !core.contains_str(langs.TAGGED_LANGUAGES, ctx.language) {
		return {}, fmt.aprintf("%s has no constraint-tag syntax; supported: %s", ctx.language, strings.join(langs.TAGGED_LANGUAGES, ", "))
	}
	only := opt_globs(r, "rules")
	findings, err := langs.enforce(ctx.source, ctx.language)
	if err != "" do return {}, err
	for f in findings {
		if len(only) > 0 && !core.contains_str(only[:], f.rule) do continue
		if is_ignored(r, f.qualified_name) do continue
		loc: Maybe(core.Source_Location)
		if f.file != "" do loc = core.Source_Location{f.file, f.line, f.line}
		msg := pick(message_for(r, {"qualified_name", "rule", "detail", "message"}, {f.qualified_name, f.rule, f.detail, f.message}), f.message)
		append(&out, Violation{rule_id = r.rule_id, severity = r.severity, qualified_name = f.qualified_name, message = msg, location = loc, signature = f.detail, key_engine = "enforce", key_rule = f.rule, waivable = true})
	}
	return out, ""
}

// `lint/rules/abstraction_candidates.py`: one violation for each candidate pair. The
// key names the pair (sorted qualified names), not the entry, the verdict or the score.
@(private = "file")
check_abstractions :: proc(r: Rule, ctx: ^Context) -> (out: [dynamic]Violation, skipped: string) {
	if ctx.source == "" || ctx.language == "" do return {}, "no source tree resolved"
	if !abstraction.has_profile(ctx.language) do return {}, fmt.aprintf("%s has no abstraction profile", ctx.language)
	threshold := abstraction.DEFAULT_THRESHOLD
	min_tokens := abstraction.DEFAULT_MIN_TOKENS
	if v, ok := core.map_get(r.options, "threshold"); ok {
		#partial switch n in v {
		case f64:
			threshold = n
		case i64:
			threshold = f64(n)
		case string:
			threshold = strconv.parse_f64(n) or_else threshold
		}
	}
	if v, ok := core.map_get(r.options, "min_tokens"); ok {
		#partial switch n in v {
		case i64:
			min_tokens = int(n)
		case f64:
			min_tokens = int(n)
		}
	}
	units := opt_globs(r, "units")
	verdicts := opt_globs(r, "verdicts")
	rows, err := abstraction.find_candidates(ctx.source, ctx.language, threshold, min_tokens)
	if err != "" do return {}, err
	for row in rows {
		a, b := row.a, row.b
		if len(units) > 0 && !core.contains_str(units[:], a.kind) do continue
		if len(verdicts) > 0 && !core.contains_str(verdicts[:], row.verdict) do continue
		if is_ignored(r, a.qualname) || is_ignored(r, b.qualname) do continue
		first_side, second_side := a, b
		if b.qualname < a.qualname do first_side, second_side = b, a
		detail := strings.join(row.notes[:], "; ")
		score := fmt.aprintf("%.3f", row.score)
		default_msg := strings.concatenate({fmt.aprintf("'%s' and '%s' (%s:%d) are %s (%s, %s). ", a.qualname, b.qualname, b.path, b.line, row.verdict, score, row.reason), strings.concatenate({detail, ". "}) if detail != "" else "", row.hint})
		msg := pick(message_for(r, {"a", "b", "verdict", "score", "reason", "notes", "hint"}, {a.qualname, b.qualname, row.verdict, score, row.reason, detail, row.hint}), default_msg)
		append(&out, Violation{rule_id = r.rule_id, severity = r.severity, qualified_name = first_side.qualname, message = msg, location = core.Source_Location{first_side.path, first_side.line, first_side.line}, signature = second_side.qualname, key_engine = "check", key_rule = "abstraction-candidates", waivable = true})
	}
	return out, ""
}

lock_options :: proc(r: Rule) -> (lock.Options, string) {
	tv, _ := core.map_get(r.options, "targets")
	targets: [dynamic]string
	if core.truthy(tv) {
		l, ok := tv.(core.List)
		if !ok do return {}, fmt.aprintf("%s: 'targets' must be a list of globs", r.rule_id)
		for x in l do append(&targets, core.value_str(x))
	}
	return lock.Options{include_docstrings = core.get_bool(r.options, "include_docstrings"), patterns = targets[:]}, ""
}

lock_inputs :: proc(ctx: ^Context) -> string {
	if ctx.source == "" || ctx.language == "" do return "no source tree resolved"
	if !core.contains_str(langs.LOCKABLE_LANGUAGES, ctx.language) {
		return fmt.aprintf("%s has no AST fingerprinter; implementation locks support %s", ctx.language, strings.join(langs.LOCKABLE_LANGUAGES, ", "))
	}
	if ctx.config_dir == "" do return "no .cdec/ folder resolved to read the lock ledger from"
	return ""
}

@(private = "file")
check_locks :: proc(r: Rule, ctx: ^Context) -> (out: [dynamic]Violation, skipped: string) {
	if s := lock_inputs(ctx); s != "" do return {}, s
	opts, oerr := lock_options(r)
	if oerr != "" do return {}, oerr
	ledger, lerr := lock.load_locks(ctx.config_dir)
	if lerr != "" do return {}, lerr
	report, cerr := lock.check_locks(ctx.source, ctx.language, &ledger, opts)
	if cerr != "" do return {}, cerr
	for v in report.violations {
		if is_ignored(r, v.target) do continue
		loc: Maybe(core.Source_Location)
		if v.file != "" do loc = core.Source_Location{v.file, v.line, v.line}
		msg := pick(message_for(r, {"qualified_name", "kind", "message"}, {v.target, v.kind, v.message}), v.message)
		append(&out, Violation{rule_id = r.rule_id, severity = r.severity, qualified_name = v.target, message = msg, location = loc, key_engine = "lock", key_rule = v.kind, waivable = false})
	}
	return out, ""
}

// The reference model of a reference-architecture rule.
rule_reference_path :: proc(r: Rule, ctx: ^Context) -> (string, string) {
	if configured := core.get_str(r.options, "reference"); configured != "" {
		base := core.parent_dir(core.absolute_path(ctx.config_dir)) if ctx.config_dir != "" else "."
		if os.is_absolute_path(configured) do return configured, ""
		return core.join_path(base, configured), ""
	}
	if ctx.reference_path != "" do return ctx.reference_path, ""
	return "", "no reference model configured"
}

@(private = "file")
check_reference :: proc(r: Rule, ctx: ^Context) -> (out: [dynamic]Violation, skipped: string) {
	path, perr := rule_reference_path(r, ctx)
	if perr != "" do return {}, perr
	if !core.is_file(path) do return {}, fmt.aprintf("reference model not found: %s. Snapshot one with `cdec check --automatic-exceptions reference`.", path)
	if ctx.source == "" || ctx.language == "" do return {}, "no source tree resolved"
	ref, lerr := core.load_model(path)
	if lerr != "" do return {}, lerr
	// A fresh parse: in the annotated diff a removed class is still there.
	current, cerr := langs.parse_source(ctx.source, ctx.language)
	if cerr != "" do return {}, cerr
	deviations, derr := reference.compare_to_reference(ref, current)
	if derr != "" do return {}, derr
	only := opt_globs(r, "categories")
	for d in deviations {
		if len(only) > 0 && !core.contains_str(only[:], d.category) do continue
		if is_ignored(r, d.qualified_name) do continue
		member, has_member := d.member.?
		msg := pick(message_for(r, {"qualified_name", "category", "member", "message"}, {d.qualified_name, d.category, member, d.message}), d.message)
		append(&out, Violation{rule_id = r.rule_id, severity = r.severity, qualified_name = d.qualified_name, message = msg, signature = member if has_member else d.category, key_engine = "reference", key_rule = d.category, waivable = true})
	}
	return out, ""
}
