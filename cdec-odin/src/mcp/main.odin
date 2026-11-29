// `cdec-mcp`: the MCP server over stdio (`mcp/server.py`). Every tool calls
// the same library code as the CLI, so a key that a tool returns is a key
// that `cdec exceptions allow` accepts.
//
// stdout is the transport: nothing here prints. Each tool works in the
// per-message arena of odin-mcp (tree-sitter too), freed after the reply.
package main

import "base:runtime"
import "core:encoding/json"
import "core:fmt"
import "core:mem"
import "core:os"
import "core:strings"
import "cdec:core"
import "cdec:langs"
import "cdec:lint"
import "cdec:lock"
import "cdec:waivers"
import mcp "deps:odin-mcp/mcp"
import ts "deps:odin-tree-sitter"

VERSION :: "0.1.1"

project_root: string

INSTRUCTIONS :: `code-constraints (cdec) enforces architectural and implementation constraints on a codebase. Everything lives in one committed file, .cdec/rules.yaml: the settings, the rules enforced, the exceptions granted, and the digests of frozen implementations.

cdec_check is the whole gate. Four kinds of rule run inside it, each with its own key prefix:
  V- configured architectural rules (drift, dependencies, naming, shape)
  F- tag-conformance: does the code OBEY its @sealed / @immutable / @factory / @no_instantiation tags
  L- implementation-locks: did an @locked body CHANGE at all
  R- reference-architecture: any structural deviation from .cdec/reference.xmi

Gate a change: cdec_check. Triage: cdec_issues. Accept a violation: cdec_allow(keys, reason). Locks are NOT acceptable that way; approve one with cdec_accept(what=["locks"], force=true, target=[...]). Adopt on old code: cdec_accept(what=["rules"]). Agree a design: write a model .json, then cdec_reference_set to make it the target.

Every issue carries a stable key derived from its identity, never from a file offset.`

main :: proc() {
	project_root = os.get_working_directory(context.allocator) or_else "."
	if env := core.get_env("CDEC_PROJECT_ROOT"); env != "" do project_root = env
	args := os.args[1:]
	for i := 0; i < len(args); i += 1 {
		a := args[i]
		switch {
		case a == "--project-root" && i + 1 < len(args):
			project_root = args[i + 1]
			i += 1
		case strings.has_prefix(a, "--project-root="):
			project_root = a[len("--project-root="):]
		case a == "--transport" || a == "--log-level":
			i += 1 // stdio is the only transport; logging goes nowhere
		case a == "--help" || a == "-h":
			fmt.eprintln("usage: cdec-mcp [--project-root DIR]  (MCP over stdio)")
			os.exit(0)
		}
	}
	project_root = core.absolute_path(project_root)

	s: mcp.MCPServer
	mcp.server_init(&s, "code-constraints", VERSION)
	for t in TOOLS {
		mcp.server_register_tool(&s, mcp.Tool{defn = mcp.ToolDefinition{name = t.name, description = t.description, input_schema = t.schema}, simple_handler = t.handler})
	}
	mcp.server_register_resource(&s, mcp.Resource_Def{uri = "cdec://instructions", name = "instructions", description = "How to use the code-constraints tools", mime_type = "text/plain", simple_handler = instructions_resource})
	mcp.server_run(&s)
}

instructions_resource :: proc(uri: string, allocator: runtime.Allocator) -> mcp.Resource_Result {
	return mcp.resource_ok(INSTRUCTIONS, "text/plain")
}

Tool_Def :: struct {
	name, description, schema: string,
	handler:                   mcp.Simple_Tool_Handler,
}

// ---------- argument access ----------

Args :: struct {
	obj: json.Object,
}

args_of :: proc(params: json.Value) -> Args {
	o, _ := params.(json.Object)
	return Args{o}
}

arg_str :: proc(a: Args, key: string) -> string {
	v, ok := a.obj[key]
	if !ok do return ""
	s, is_str := v.(json.String)
	return string(s) if is_str else ""
}

arg_bool :: proc(a: Args, key: string) -> bool {
	v, ok := a.obj[key]
	if !ok do return false
	b, is_bool := v.(json.Boolean)
	return bool(b) if is_bool else false
}

arg_list :: proc(a: Args, key: string) -> [dynamic]string {
	out: [dynamic]string
	v, ok := a.obj[key]
	if !ok do return out
	#partial switch x in v {
	case json.Array:
		for item in x do if s, is_str := item.(json.String); is_str do append(&out, string(s))
	case json.String:
		append(&out, string(x))
	}
	return out
}

// A path from a tool argument, resolved against the project root.
resolve :: proc(p: string) -> string {
	if p == "" do return ""
	if os.is_absolute_path(p) do return core.absolute_path(p)
	return core.absolute_path(core.join_path(project_root, p))
}

config_dir_of :: proc(a: Args) -> string {
	if c := arg_str(a, "config_dir"); c != "" do return resolve(c)
	return core.join_path(project_root, ".cdec")
}

rel :: proc(p: string) -> string {
	root := strings.concatenate({strings.trim_suffix(core.to_slash(project_root), "/"), "/"})
	s := core.to_slash(p)
	if strings.has_prefix(strings.to_lower(s), strings.to_lower(root)) do return s[len(root):]
	return p
}

// tree-sitter allocates through this. The server handles one message at a
// time, so one global, re-pointed at the arena of each message, is enough.
ts_compat: mem.Compat_Allocator

// Switch every allocation, tree-sitter's too, to the per-message arena.
begin_tool :: proc(allocator: runtime.Allocator) -> runtime.Allocator {
	mem.compat_allocator_init(&ts_compat, allocator)
	ts.set_odin_allocator(mem.compat_allocator(&ts_compat))
	return allocator
}

ok_json :: proc(v: core.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	return mcp.tool_ok(core.json_dumps(v, 2), allocator)
}

fail :: proc(msg: string, allocator: runtime.Allocator, kind := mcp.Tool_Error_Kind.Invalid_Params) -> mcp.Tool_Result {
	return mcp.tool_error(kind, msg, allocator)
}

strs :: proc(xs: []string) -> core.List {
	l: core.List
	for x in xs do append(&l, x)
	return l
}

// ---------- the tools ----------

TOOLS := [?]Tool_Def {
	{"cdec_status", "Show how code-constraints is configured for this project: language, source, reference, rules, exceptions and locks. Start here when you do not know whether a repo uses cdec.", `{"type":"object","properties":{"config_dir":{"type":"string"}}}`, tool_status},
	{"cdec_rules", "List the constraint tags that can be written on code (@no_instantiation, [Sealed], ---@cdec layer(...), ...) with their targets and parameters.", `{"type":"object","properties":{}}`, tool_rules},
	{"cdec_rule_types", "List the rule types that can appear in .cdec/rules.yaml, with their default scope.", `{"type":"object","properties":{}}`, tool_rule_types},
	{"cdec_check", "Check the project against every rule in .cdec/rules.yaml. `ok` is the verdict. Every violation carries a `key` that cdec_allow accepts, except lock violations.", `{"type":"object","properties":{"config_dir":{"type":"string"},"source":{"type":"string"},"reference":{"type":"string"},"base_ref":{"type":"string"},"repo":{"type":"string"},"fail_on":{"type":"string","enum":["error","warning","none"]},"bypass_locks":{"type":"boolean"},"bypass_reason":{"type":"string"}}}`, tool_check},
	{"cdec_accept", "Record the code as it stands now as approved, instead of failing on it (cdec check --automatic-exceptions). Ask the user first. what: rules (grandfather every current violation), locks (record digests of newly @locked code; with force=true accept a CHANGED frozen body, naming it in target), reference (re-snapshot .cdec/reference.xmi).", `{"type":"object","properties":{"what":{"type":"array","items":{"type":"string","enum":["rules","locks","reference"]}},"config_dir":{"type":"string"},"source":{"type":"string"},"reference":{"type":"string"},"base_ref":{"type":"string"},"repo":{"type":"string"},"force":{"type":"boolean"},"target":{"type":"array","items":{"type":"string"}}},"required":["what"]}`, tool_accept},
	{"cdec_locks", "List which elements are lockable, which are tagged @locked, and which the ledger records.", `{"type":"object","properties":{"source":{"type":"string"},"lang":{"type":"string"},"config_dir":{"type":"string"}}}`, tool_locks},
	{"cdec_issues", "Every issue cdec check reports right now, as one keyed list. Filter by engine (check|enforce|lock|reference) or rule_id. include_waived=true also lists accepted issues.", `{"type":"object","properties":{"config_dir":{"type":"string"},"source":{"type":"string"},"reference":{"type":"string"},"base_ref":{"type":"string"},"repo":{"type":"string"},"include_waived":{"type":"boolean"},"engine":{"type":"string"},"rule_id":{"type":"string"}}}`, tool_issues},
	{"cdec_allow", "Accept issues by key, recording them in the exceptions: section of .cdec/rules.yaml. Ask the user first and always pass a reason. Lock issues (L-...) are refused.", `{"type":"object","properties":{"keys":{"type":"array","items":{"type":"string"}},"reason":{"type":"string"},"config_dir":{"type":"string"},"source":{"type":"string"},"reference":{"type":"string"},"base_ref":{"type":"string"},"repo":{"type":"string"},"dry_run":{"type":"boolean"}},"required":["keys"]}`, tool_allow},
	{"cdec_exceptions_list", "Show what is currently accepted as an exception, and why. Needs no parse.", `{"type":"object","properties":{"config_dir":{"type":"string"},"engine":{"type":"string"}}}`, tool_exceptions_list},
	{"cdec_exception_remove", "Withdraw exceptions by key so those issues block again. Needs no parse.", `{"type":"object","properties":{"keys":{"type":"array","items":{"type":"string"}},"config_dir":{"type":"string"},"dry_run":{"type":"boolean"}},"required":["keys"]}`, tool_exception_remove},
	{"cdec_exceptions_prune", "Drop exceptions for issues that no longer occur (only for the engines that ran).", `{"type":"object","properties":{"config_dir":{"type":"string"},"source":{"type":"string"},"reference":{"type":"string"},"base_ref":{"type":"string"},"repo":{"type":"string"},"dry_run":{"type":"boolean"}}}`, tool_exceptions_prune},
	{"cdec_parse", "Parse a source tree into a model file. The extension of `out` picks the format: .json (editor JSON) or .xmi (XMI 2.1).", `{"type":"object","properties":{"out":{"type":"string"},"source":{"type":"string"},"lang":{"type":"string"},"config_dir":{"type":"string"}},"required":["out"]}`, tool_parse},
	{"cdec_convert", "Convert a model file between XMI 2.1 and editor JSON.", `{"type":"object","properties":{"src":{"type":"string"},"dest":{"type":"string"}},"required":["src","dest"]}`, tool_convert},
	{"cdec_diff", "Diff two model files (.xmi or .json) into an annotated model: every element carries added / removed / changed / unchanged.", `{"type":"object","properties":{"old":{"type":"string"},"new":{"type":"string"},"out":{"type":"string"}},"required":["old","new","out"]}`, tool_diff},
	{"cdec_info", "What a model file is: a snapshot or a design, its starting point, and why.", `{"type":"object","properties":{"model":{"type":"string"}},"required":["model"]}`, tool_info},
	{"cdec_design", "Start a design file: a copy of a model (or of the code, start=code) that records its starting point, title and rationale.", `{"type":"object","properties":{"out":{"type":"string"},"start":{"type":"string"},"title":{"type":"string"},"why":{"type":"string"},"source":{"type":"string"},"lang":{"type":"string"},"config_dir":{"type":"string"}},"required":["out"]}`, tool_design},
	{"cdec_reference_set", "Make an authored model file (.json or .xmi) the target architecture: it becomes .cdec/reference.xmi, which the reference-architecture rule and every scope: diff rule compare with.", `{"type":"object","properties":{"model":{"type":"string"},"reference":{"type":"string"},"config_dir":{"type":"string"},"title":{"type":"string"},"message":{"type":"string"}},"required":["model"]}`, tool_reference_set},
}

tool_status :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	cfg_dir := config_dir_of(a)
	out := core.new_map()
	core.map_set(out, "project_root", project_root)
	core.map_set(out, "config_dir", rel(cfg_dir))
	core.map_set(out, "rules_file", rel(lint.rules_path(cfg_dir)))
	core.map_set(out, "configured", false)
	cfg, err := lint.load_project_config(cfg_dir)
	if err != "" {
		core.map_set(out, "error", err)
		core.map_set(out, "hint", "Run `cdec init` in the project to scaffold `.cdec/rules.yaml`.")
		return ok_json(out, allocator)
	}
	rules: core.List
	rules_error: core.Value = core.Null{}
	if loaded, rerr := lint.load_rules(cfg_dir); rerr == "" {
		for r in loaded {
			m := core.new_map()
			core.map_set(m, "id", r.rule_id)
			core.map_set(m, "type", r.type_name)
			core.map_set(m, "severity", lint.SEVERITY_NAMES[r.severity])
			core.map_set(m, "scope", r.scope)
			append(&rules, m)
		}
	} else {
		rules_error = rerr
	}
	store, _ := waivers.load_waivers(cfg_dir)
	ledger, _ := lock.load_locks(cfg_dir)
	ref := lint.reference_path(cfg)
	refm := core.new_map()
	core.map_set(refm, "path", rel(ref))
	core.map_set(refm, "exists", core.is_file(ref))
	scopes := core.new_map()
	for k, i in cfg.scopes.keys do core.map_set(scopes, k, rel(cfg.scopes.values[i]))
	core.map_set(out, "configured", true)
	core.map_set(out, "language", cfg.language)
	core.map_set(out, "source", rel(cfg.source))
	core.map_set(out, "scopes", scopes)
	core.map_set(out, "reference", refm)
	core.map_set(out, "rules", rules)
	core.map_set(out, "rules_error", rules_error)
	core.map_set(out, "exceptions", i64(len(store.waivers)))
	core.map_set(out, "locks", i64(len(ledger.keys)))
	if legacy := lint.legacy_files(cfg_dir); len(legacy) > 0 {
		l: core.List
		for p in legacy do append(&l, rel(p))
		core.map_set(out, "legacy_files", l)
		core.map_set(out, "legacy_hint", "These per-concern files are superseded by rules.yaml. They are still read; fold them in with `cdec init --migrate`.")
	}
	return ok_json(out, allocator)
}

tool_rules :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	shims := core.new_map()
	core.map_set(shims, "python_import", strs({"cdec_rules", "code_constraints.rules"}))
	core.map_set(shims, "csharp_using", core.CSHARP_SHIM_NAMESPACE)
	core.map_set(shims, "julia_using", "CdecRules")
	core.map_set(shims, "lua_odin_comment", "---@cdec <tag> / //@cdec <tag>")
	core.map_set(shims, "note", "A tag is only recognised when imported from the shim namespace, so unrelated decorators never false-match.")
	rules: core.List
	for spec in core.RULE_CATALOG {
		m := core.new_map()
		core.map_set(m, "id", spec.id)
		core.map_set(m, "python", fmt.aprintf("@%s", spec.python_name))
		core.map_set(m, "csharp", fmt.aprintf("[%s]", spec.csharp_name))
		core.map_set(m, "targets", strs(core.sorted_strings(spec.targets)[:]))
		core.map_set(m, "params", strs(spec.params))
		core.map_set(m, "enforcement", spec.enforcement)
		core.map_set(m, "summary", spec.summary)
		append(&rules, m)
	}
	out := core.new_map()
	core.map_set(out, "shims", shims)
	core.map_set(out, "rules", rules)
	return ok_json(out, allocator)
}

tool_rule_types :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	l: core.List
	for name in lint.known_rule_types() {
		t, _ := lint.rule_type(name)
		m := core.new_map()
		core.map_set(m, "type", t.name)
		core.map_set(m, "default_scope", t.default_scope)
		core.map_set(m, "reads_source", t.reads_source)
		core.map_set(m, "baselines_itself", t.auto_accept)
		core.map_set(m, "key_prefix", core.key_prefix(lint.rule_engines(t.name)) or_else "V")
		append(&l, m)
	}
	out := core.new_map()
	core.map_set(out, "rule_types", l)
	return ok_json(out, allocator)
}

Project_Inputs :: struct {
	cfg_dir:  string,
	cfg:      lint.Project_Config,
	rules:    [dynamic]lint.Rule,
	source:   string,
	baseline: lint.Baseline_Options,
}

project_inputs :: proc(a: Args) -> (p: Project_Inputs, err: string) {
	p.cfg_dir = config_dir_of(a)
	cfg, cerr := lint.load_project_config(p.cfg_dir)
	if cerr != "" do return {}, cerr
	p.cfg = cfg
	rules, rerr := lint.load_rules(p.cfg_dir)
	if rerr != "" do return {}, rerr
	p.rules = rules
	p.source = resolve(arg_str(a, "source")) if arg_str(a, "source") != "" else lint.source_for(cfg, "check")
	repo := resolve(arg_str(a, "repo")) if arg_str(a, "repo") != "" else project_root
	p.baseline = lint.Baseline_Options{reference = resolve(arg_str(a, "reference")), base_ref = arg_str(a, "base_ref"), repo = repo}
	return p, ""
}

tool_check :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	p, err := project_inputs(a)
	if err != "" do return fail(err, allocator)
	fail_on, fok := lint.parse_fail_on(arg_str(a, "fail_on") if arg_str(a, "fail_on") != "" else "error")
	if !fok do return fail("fail_on must be error, warning or none", allocator)
	head, perr := langs.parse_source(p.source, p.cfg.language)
	if perr != "" do return fail(perr, allocator)
	report, rerr := lint.run_check(head, p.rules[:], p.cfg, lint.Run_Options{source = p.source, language = p.cfg.language, baseline = p.baseline, filtered = true, bypass_locks = arg_bool(a, "bypass_locks"), bypass_reason = arg_str(a, "bypass_reason")})
	if rerr != "" do return fail(rerr, allocator)
	_, has_diff, _, _ := lint.resolve_baseline(head, p.cfg.language, p.cfg, p.baseline)
	out := lint.report_json(report)
	core.map_set(out, "ok", !lint.has_failures(report, fail_on))
	core.map_set(out, "source", rel(p.source))
	core.map_set(out, "language", p.cfg.language)
	core.map_set(out, "has_baseline", has_diff)
	core.map_set(out, "rules_file", rel(lint.rules_path(p.cfg_dir)))
	core.map_set(out, "text", lint.report_human(report))
	return ok_json(out, allocator)
}

tool_accept :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	what := arg_list(a, "what")
	if len(what) == 0 do return fail("`what` must name at least one of: rules, locks, reference", allocator)
	for w in what do if w != "rules" && w != "locks" && w != "reference" do return fail(fmt.aprintf("unknown `what`: %s", w), allocator)
	only := arg_list(a, "target")
	if len(only) > 0 && !core.contains_str(what[:], "locks") do return fail("`target` applies to what=[\"locks\"]", allocator)
	p, err := project_inputs(a)
	if err != "" do return fail(err, allocator)
	snapshot_source := resolve(arg_str(a, "source")) if arg_str(a, "source") != "" else lint.source_for(p.cfg, "snapshots")
	res := lint.accept(what[:], p.rules[:], p.cfg, p.source, snapshot_source, p.cfg.language, p.baseline, arg_bool(a, "force"), only[:])
	if res.err != "" do return fail(res.err, allocator, .Internal)
	recorded := core.new_map()
	skipped: core.List
	for step in res.steps {
		if step.skipped != "" {
			sm := core.new_map()
			core.map_set(sm, "what", step.what)
			core.map_set(sm, "reason", step.skipped)
			append(&skipped, sm)
		}
		lines, _ := core.map_get(recorded, step.what)
		l, _ := lines.(core.List)
		for x in step.lines do append(&l, x)
		core.map_set(recorded, step.what, l)
	}
	out := core.new_map()
	core.map_set(out, "ok", true)
	if core.contains_str(what[:], "rules") {
		g: core.List
		for v in res.grandfathered {
			m := core.new_map()
			core.map_set(m, "key", lint.violation_key(v))
			core.map_set(m, "rule_id", v.rule_id)
			core.map_set(m, "qualified_name", v.qualified_name)
			append(&g, m)
		}
		core.map_set(recorded, "rules", g)
		if len(res.refused) > 0 {
			nf: core.List
			for v in res.refused {
				m := core.new_map()
				core.map_set(m, "key", lint.violation_key(v))
				core.map_set(m, "qualified_name", v.qualified_name)
				append(&nf, m)
			}
			core.map_set(out, "not_grandfathered", nf)
			core.map_set(out, "hint", "Lock violations are never grandfathered as exceptions. Accept one with cdec_accept(what=['locks'], force=True, target=[...]), naming the approved element, and only with the user's approval.")
		}
	}
	core.map_set(out, "recorded", recorded)
	core.map_set(out, "skipped", skipped)
	core.map_set(out, "rules_file", rel(lint.rules_path(p.cfg_dir)))
	return ok_json(out, allocator)
}

tool_locks :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	cfg_dir := config_dir_of(a)
	cfg, cerr := lint.load_project_config(cfg_dir)
	has_cfg := cerr == ""
	source := resolve(arg_str(a, "source")) if arg_str(a, "source") != "" else (lint.source_for(cfg, "check") if has_cfg else "")
	lang := arg_str(a, "lang") if arg_str(a, "lang") != "" else (cfg.language if has_cfg else "")
	if source == "" || lang == "" do return fail("no source given and none found in .cdec/rules.yaml; pass `source` and `lang`.", allocator)
	opts := lock.Options{}
	rule_configured := false
	if rules, rerr := lint.load_rules(cfg_dir); rerr == "" {
		for r in rules {
			if r.type_name != "implementation-locks" do continue
			rule_configured = true
			if o, oerr := lint.lock_options(r); oerr == "" do opts = o
			break
		}
	}
	ledger, lerr := lock.load_locks(cfg_dir)
	if lerr != "" do return fail(lerr, allocator)
	targets, terr := lock.collect_targets(source, lang, opts)
	if terr != "" do return fail(terr, allocator)
	rows: core.List
	names: map[string]bool
	tagged, baselined := 0, 0
	for t in targets {
		names[t.target] = true
		entry, recorded := ledger.entries[t.target]
		m := core.new_map()
		core.map_set(m, "target", t.target)
		core.map_set(m, "kind", t.kind)
		core.map_set(m, "file", t.file)
		core.map_set(m, "line", i64(t.line))
		is_tagged := lock.is_locked_target(t, opts.patterns)
		core.map_set(m, "tagged", is_tagged)
		core.map_set(m, "baselined", recorded)
		core.map_set(m, "digest", entry.digest if recorded else core.Value(core.Null{}))
		if is_tagged do tagged += 1
		if recorded do baselined += 1
		append(&rows, m)
	}
	stale: core.List
	for k in ledger.keys do if k not_in names do append(&stale, k)
	summary := core.new_map()
	core.map_set(summary, "lockable", i64(len(rows)))
	core.map_set(summary, "tagged", i64(tagged))
	core.map_set(summary, "baselined", i64(baselined))
	core.map_set(summary, "stale", i64(len(stale)))
	out := core.new_map()
	core.map_set(out, "rules_file", rel(lint.rules_path(cfg_dir)))
	core.map_set(out, "rule_configured", rule_configured)
	core.map_set(out, "targets", rows)
	core.map_set(out, "stale_entries", stale)
	core.map_set(out, "summary", summary)
	return ok_json(out, allocator)
}

collect :: proc(a: Args) -> (waivers.Collected, string, string) {
	cfg_dir := config_dir_of(a)
	repo := resolve(arg_str(a, "repo")) if arg_str(a, "repo") != "" else project_root
	c, err := lint.collect_issues(cfg_dir, resolve(arg_str(a, "source")), lint.Baseline_Options{reference = resolve(arg_str(a, "reference")), base_ref = arg_str(a, "base_ref"), repo = repo})
	return c, cfg_dir, err
}

issue_json :: proc(i: waivers.Issue) -> ^core.Map {
	m := core.new_map()
	core.map_set(m, "key", waivers.issue_key(i))
	core.map_set(m, "engine", i.engine)
	core.map_set(m, "rule", i.rule)
	core.map_set(m, "rule_id", i.rule_id)
	core.map_set(m, "qualified_name", i.qualified_name)
	core.map_set(m, "detail", i.detail)
	core.map_set(m, "message", i.message)
	core.map_set(m, "severity", i.severity)
	core.map_set(m, "file", i.file)
	core.map_set(m, "line", i64(i.line))
	core.map_set(m, "waived", i.waived)
	core.map_set(m, "waiver_reason", i.waiver_reason)
	core.map_set(m, "waivable", i.waivable)
	return m
}

tool_issues :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	collected, _, err := collect(a)
	if err != "" do return fail(err, allocator)
	engine, rule_id := arg_str(a, "engine"), arg_str(a, "rule_id")
	issues: core.List
	open, waived := 0, 0
	by_engine := core.new_map()
	counts: map[string]i64
	for i in collected.issues {
		if !arg_bool(a, "include_waived") && i.waived do continue
		if engine != "" && i.engine != engine do continue
		if rule_id != "" && i.rule_id != rule_id do continue
		append(&issues, issue_json(i))
		if i.waived do waived += 1
		else do open += 1
		counts[i.engine] += 1
	}
	for e in ([]string{"check", "enforce", "lock", "reference"}) do core.map_set(by_engine, e, counts[e])
	skipped: core.List
	for s in collected.skipped {
		m := core.new_map()
		core.map_set(m, "rule_id", s[0])
		core.map_set(m, "reason", s[1])
		append(&skipped, m)
	}
	summary := core.new_map()
	core.map_set(summary, "total", i64(len(issues)))
	core.map_set(summary, "open", i64(open))
	core.map_set(summary, "waived", i64(waived))
	core.map_set(summary, "by_engine", by_engine)
	out := core.new_map()
	core.map_set(out, "ok", open == 0)
	core.map_set(out, "rules_file", rel(collected.ledger_path))
	core.map_set(out, "rules_ran", strs(core.sorted_strings(collected.rules_ran[:])[:]))
	core.map_set(out, "engines_ran", strs(core.sorted_strings(collected.engines_ran[:])[:]))
	core.map_set(out, "skipped", skipped)
	core.map_set(out, "issues", issues)
	core.map_set(out, "summary", summary)
	return ok_json(out, allocator)
}

apply_json :: proc(r: waivers.Apply_Result) -> ^core.Map {
	m := core.new_map()
	allowed: core.List
	for i in r.allowed do append(&allowed, issue_json(i))
	already: core.List
	for i in r.already_waived do append(&already, waivers.issue_key(i))
	removed: core.List
	for w in r.removed do append(&removed, waivers.waiver_key(w))
	refused: core.List
	for pair in r.refused {
		rm := core.new_map()
		core.map_set(rm, "key", pair[0])
		core.map_set(rm, "reason", pair[1])
		append(&refused, rm)
	}
	core.map_set(m, "allowed", allowed)
	core.map_set(m, "already_waived", already)
	core.map_set(m, "removed", removed)
	core.map_set(m, "unknown", strs(r.unknown[:]))
	core.map_set(m, "refused", refused)
	core.map_set(m, "not_waived", strs(r.not_waived[:]))
	core.map_set(m, "malformed", strs(r.malformed[:]))
	core.map_set(m, "problems", strs(r.problems[:]))
	core.map_set(m, "changed", waivers.apply_changed(r))
	core.map_set(m, "failed", waivers.apply_failed(r))
	return m
}

tool_allow :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	keys := arg_list(a, "keys")
	if len(keys) == 0 do return fail("`keys` is required", allocator)
	collected, cfg_dir, err := collect(a)
	if err != "" do return fail(err, allocator)
	result := waivers.allow_keys(&collected.store, &collected, keys[:], arg_str(a, "reason"))
	dry := arg_bool(a, "dry_run")
	if waivers.apply_changed(result) && !dry do waivers.save_waivers(cfg_dir, &collected.store)
	out := apply_json(result)
	core.map_set(out, "ok", !waivers.apply_failed(result))
	core.map_set(out, "rules_file", rel(collected.ledger_path))
	core.map_set(out, "written", waivers.apply_changed(result) && !dry)
	core.map_set(out, "dry_run", dry)
	return ok_json(out, allocator)
}

waiver_json :: proc(w: waivers.Waiver) -> ^core.Map {
	m := core.new_map()
	core.map_set(m, "key", waivers.waiver_key(w))
	core.map_set(m, "engine", w.engine)
	core.map_set(m, "rule", w.rule)
	core.map_set(m, "qualified_name", w.qualified_name)
	core.map_set(m, "detail", w.detail)
	core.map_set(m, "reason", w.reason)
	core.map_set(m, "added", w.added)
	core.map_set(m, "added_by", w.added_by)
	return m
}

tool_exceptions_list :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	cfg_dir := config_dir_of(a)
	store, err := waivers.load_waivers(cfg_dir)
	if err != "" do return fail(err, allocator)
	engine := arg_str(a, "engine")
	list: [dynamic]waivers.Waiver
	for w in store.waivers do if engine == "" || w.engine == engine do append(&list, w)
	sorted := core.List{}
	tmp := list[:]
	for i in 1 ..< len(tmp) do for j := i; j > 0 && waivers.waiver_less(tmp[j], tmp[j - 1]); j -= 1 do tmp[j], tmp[j - 1] = tmp[j - 1], tmp[j]
	for w in tmp do append(&sorted, waiver_json(w))
	out := core.new_map()
	core.map_set(out, "rules_file", rel(lint.rules_path(cfg_dir)))
	core.map_set(out, "exceptions", sorted)
	core.map_set(out, "count", i64(len(list)))
	return ok_json(out, allocator)
}

tool_exception_remove :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	keys := arg_list(a, "keys")
	if len(keys) == 0 do return fail("`keys` is required", allocator)
	cfg_dir := config_dir_of(a)
	store, err := waivers.load_waivers(cfg_dir)
	if err != "" do return fail(err, allocator)
	result := waivers.remove_keys(&store, keys[:])
	dry := arg_bool(a, "dry_run")
	if waivers.apply_changed(result) && !dry do waivers.save_waivers(cfg_dir, &store)
	out := apply_json(result)
	core.map_set(out, "ok", len(result.malformed) == 0 && len(result.not_waived) == 0)
	core.map_set(out, "rules_file", rel(lint.rules_path(cfg_dir)))
	core.map_set(out, "written", waivers.apply_changed(result) && !dry)
	core.map_set(out, "dry_run", dry)
	return ok_json(out, allocator)
}

tool_exceptions_prune :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	collected, cfg_dir, err := collect(a)
	if err != "" do return fail(err, allocator)
	stale := waivers.prune(&collected.store, &collected)
	dry := arg_bool(a, "dry_run")
	if len(stale) > 0 && !dry do waivers.save_waivers(cfg_dir, &collected.store)
	pruned: core.List
	for w in stale do append(&pruned, waiver_json(w))
	out := core.new_map()
	core.map_set(out, "ok", true)
	core.map_set(out, "rules_file", rel(collected.ledger_path))
	core.map_set(out, "written", len(stale) > 0 && !dry)
	core.map_set(out, "dry_run", dry)
	core.map_set(out, "pruned", pruned)
	core.map_set(out, "engines_ran", strs(core.sorted_strings(collected.engines_ran[:])[:]))
	return ok_json(out, allocator)
}

// (source, language) from the arguments, `.cdec/rules.yaml`, or detection.
source_inputs :: proc(a: Args, step: string) -> (source, lang: string, err: string) {
	cfg, cerr := lint.load_project_config(config_dir_of(a))
	has_cfg := cerr == ""
	source = resolve(arg_str(a, "source")) if arg_str(a, "source") != "" else (lint.source_for(cfg, step) if has_cfg else "")
	if source == "" do return "", "", "no source given and none found in .cdec/rules.yaml; pass `source`, or scaffold the project with `cdec init`."
	if !core.is_dir(source) do return "", "", fmt.aprintf("source is not a directory: %s", source)
	lang = arg_str(a, "lang")
	if lang == "" && has_cfg do lang = cfg.language
	if lang == "" do lang = detect_language(source)
	if lang == "" do return "", "", fmt.aprintf("could not determine a language for %s; pass `lang`.", rel(source))
	if !core.is_supported_language(lang) do return "", "", fmt.aprintf("unsupported language: %s", lang)
	return source, lang, ""
}

// `cli/detect.py`: any .svelte file wins, else the most common extension.
detect_language :: proc(root: string) -> string {
	SKIP :: []string{".git", ".venv", "venv", "node_modules", "dist", "build", ".svelte-kit", "obj", "bin", "__pycache__", ".cdec_cache"}
	if len(core.walk_source_files(root, {".svelte"}, SKIP)) > 0 do return "svelte"
	best, best_n := "", 0
	pairs := [][2]string{{"python", ".py"}, {"csharp", ".cs"}, {"typescript", ".ts"}, {"odin", ".odin"}, {"lua", ".lua"}, {"julia", ".jl"}}
	for pair in pairs {
		suffixes := []string{pair[1], ".tsx"} if pair[0] == "typescript" else []string{pair[1]}
		n := len(core.walk_source_files(root, suffixes, SKIP))
		if n > best_n do best, best_n = pair[0], n
	}
	return best
}

tool_parse :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	out_path := resolve(arg_str(a, "out"))
	if out_path == "" do return fail("`out` is required", allocator)
	source, lang, err := source_inputs(a, "snapshots")
	if err != "" do return fail(err, allocator)
	project, perr := langs.parse_source(source, lang)
	if perr != "" do return fail(perr, allocator)
	core.stamp_snapshot(project)
	if serr := core.save_model(project, out_path); serr != "" do return fail(serr, allocator)
	out := core.new_map()
	core.map_set(out, "ok", true)
	core.map_set(out, "wrote", rel(out_path))
	core.map_set(out, "source", rel(source))
	core.map_set(out, "language", lang)
	core.map_set(out, "classes", i64(core.count_classes(project)))
	core.map_set(out, "info", core.info_summary(project.info))
	return ok_json(out, allocator)
}

load :: proc(path: string) -> (^core.Project, string) {
	if !core.is_file(path) do return nil, fmt.aprintf("model file not found: %s", path)
	return core.load_model(path)
}

tool_convert :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	project, err := load(resolve(arg_str(a, "src")))
	if err != "" do return fail(err, allocator)
	dest := resolve(arg_str(a, "dest"))
	if serr := core.save_model(project, dest); serr != "" do return fail(serr, allocator)
	out := core.new_map()
	core.map_set(out, "ok", true)
	core.map_set(out, "wrote", rel(dest))
	core.map_set(out, "classes", i64(core.count_classes(project)))
	return ok_json(out, allocator)
}

tool_diff :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	old, e1 := load(resolve(arg_str(a, "old")))
	if e1 != "" do return fail(e1, allocator)
	new, e2 := load(resolve(arg_str(a, "new")))
	if e2 != "" do return fail(e2, allocator)
	annotated, derr := core.diff_projects(old, new)
	if derr != "" do return fail(derr, allocator)
	dest := resolve(arg_str(a, "out"))
	if serr := core.save_model(annotated, dest); serr != "" do return fail(serr, allocator)
	counts := core.new_map()
	tally: map[core.Diff_Status]i64
	for c in core.iter_classes(annotated) do tally[c.status] += 1
	for name, s in core.DIFF_STATUS_NAMES do core.map_set(counts, name, tally[s])
	out := core.new_map()
	core.map_set(out, "ok", true)
	core.map_set(out, "wrote", rel(dest))
	core.map_set(out, "classes", counts)
	return ok_json(out, allocator)
}

tool_info :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	project, err := load(resolve(arg_str(a, "model")))
	if err != "" do return fail(err, allocator)
	out := core.new_map()
	core.map_set(out, "info", core.info_json(project.info))
	core.map_set(out, "summary", core.info_summary(project.info))
	core.map_set(out, "classes", i64(core.count_classes(project)))
	return ok_json(out, allocator)
}

tool_design :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	out_path := resolve(arg_str(a, "out"))
	if out_path == "" do return fail("`out` is required", allocator)
	start := arg_str(a, "start")
	project: ^core.Project
	switch start {
	case "", "code":
		source, lang, err := source_inputs(a, "proposals")
		if err != "" do return fail(err, allocator)
		p, perr := langs.parse_source(source, lang)
		if perr != "" do return fail(perr, allocator)
		project = core.stamp_snapshot(p)
	case "reference":
		cfg, cerr := lint.load_project_config(config_dir_of(a))
		path := lint.reference_path(cfg) if cerr == "" else core.join_path(config_dir_of(a), lint.REFERENCE_FILENAME)
		p, lerr := load(path)
		if lerr != "" do return fail(lerr, allocator)
		project = p
	case:
		p, lerr := load(resolve(start))
		if lerr != "" do return fail(lerr, allocator)
		project = p
	}
	project.info = core.start_design(project.info, arg_str(a, "title"), arg_str(a, "why"))
	if serr := core.save_model(project, out_path); serr != "" do return fail(serr, allocator)
	out := core.new_map()
	core.map_set(out, "ok", true)
	core.map_set(out, "wrote", rel(out_path))
	core.map_set(out, "info", core.info_summary(project.info))
	core.map_set(out, "classes", i64(core.count_classes(project)))
	return ok_json(out, allocator)
}

tool_reference_set :: proc(params: json.Value, allocator: runtime.Allocator) -> mcp.Tool_Result {
	context.allocator = begin_tool(allocator)
	a := args_of(params)
	model := resolve(arg_str(a, "model"))
	project, err := load(model)
	if err != "" do return fail(err, allocator)
	cfg_dir := config_dir_of(a)
	cfg, cerr := lint.load_project_config(cfg_dir)
	has_cfg := cerr == ""
	ref := resolve(arg_str(a, "reference"))
	if ref == "" do ref = lint.reference_path(cfg) if has_cfg else core.join_path(cfg_dir, lint.REFERENCE_FILENAME)
	project.info = core.declare_goal(project.info, lint.source_for(cfg, "proposals") if has_cfg else "", arg_str(a, "title"), arg_str(a, "message"))
	if serr := core.save_model(project, ref); serr != "" do return fail(serr, allocator)
	out := core.new_map()
	core.map_set(out, "ok", true)
	core.map_set(out, "reference", rel(ref))
	core.map_set(out, "classes", i64(core.count_classes(project)))
	core.map_set(out, "info", core.info_summary(project.info))
	return ok_json(out, allocator)
}
