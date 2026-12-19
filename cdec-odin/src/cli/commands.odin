package main

import "core:fmt"
import "core:os"
import "core:slice"
import "core:strconv"
import "core:strings"
import "cdec:abstraction"
import "cdec:core"
import "cdec:langs"
import "cdec:lint"
import "cdec:lock"
import "cdec:waivers"

or_default :: proc(v, d: string) -> string {return v if v != "" else d}

dispatch :: proc(command: Command, pos: []string) -> int {
	// The engine commands take the folders of the codebase after SOURCE.
	#partial switch _ in command {
	case Model, Findings, Lockables, Abstractions:
		if len(pos) > 1 do core.source_folders = pos[1:]
	}
	switch c in command {
	case Model:
		return engine_model(c, pos)
	case Findings:
		return engine_findings(c, pos)
	case Lockables:
		return engine_lockables(c, pos)
	case Abstractions:
		return engine_abstractions(c, pos)
	case Parse:
		return cmd_parse(c, pos)
	case Convert:
		return cmd_convert(pos)
	case Diff:
		return cmd_diff(c, pos)
	case Diff_Vs_Xmi:
		return cmd_diff_vs_xmi(c, pos)
	case Diff_Xmi:
		return cmd_diff_xmi(c, pos)
	case Info:
		return cmd_info(c, pos)
	case Init:
		return cmd_init(c)
	case Check:
		return cmd_check(c)
	case Exceptions_Review:
		return cmd_review(c)
	case Exceptions_Patch:
		return cmd_patch(c)
	case Exceptions_Allow:
		return cmd_allow(c, pos)
	case Exceptions_Remove:
		return cmd_remove(c, pos)
	case Exceptions_List:
		return cmd_list(c)
	case Exceptions_Prune:
		return cmd_prune(c)
	case Reference_Set:
		return cmd_reference_set(c, pos)
	case Locks:
		return cmd_locks(c)
	}
	return 2
}

parse_tree :: proc(path, lang: string) -> (^core.Project, int) {
	if !core.is_supported_language(lang) {
		return nil, bad_parameter("unsupported language: %s", lang)
	}
	project, err := langs.parse_source(path, lang)
	if err != "" {
		err_echo("%s", err)
		return nil, 1
	}
	return project, 0
}

load_model_cli :: proc(path: string) -> (^core.Project, int) {
	if !core.is_file(path) {
		err_echo("Error: Invalid value: File '%s' does not exist.", path)
		return nil, 2
	}
	p, err := core.load_model(path)
	if err != "" {
		err_echo("%s", err)
		return nil, 1
	}
	return p, 0
}

save_model_cli :: proc(p: ^core.Project, path: string) -> int {
	if err := core.save_model(p, path); err != "" {
		err_echo("%s", err)
		return 1
	}
	return 0
}

// ---------- model files ----------

cmd_parse :: proc(c: Parse, pos: []string) -> int {
	if !need_positionals(pos, "path") do return 2
	if !core.is_dir(pos[0]) do return bad_parameter("Directory '%s' does not exist.", pos[0])
	project, code := parse_tree(pos[0], c.lang)
	if code != 0 do return code
	core.stamp_snapshot(project)
	if save_model_cli(project, c.out) != 0 do return 1
	echof("wrote %s", c.out)
	return 0
}

cmd_convert :: proc(pos: []string) -> int {
	if !need_positionals(pos, "src", "dest") do return 2
	project, code := load_model_cli(pos[0])
	if code != 0 do return code
	if save_model_cli(project, pos[1]) != 0 do return 1
	echof("wrote %s", pos[1])
	return 0
}

diff_and_save :: proc(old, new: ^core.Project, out: string) -> int {
	annotated, err := core.diff_projects(old, new)
	if err != "" {
		err_echo("%s", err)
		return 1
	}
	if save_model_cli(annotated, out) != 0 do return 1
	echof("wrote %s", out)
	return 0
}

cmd_diff_xmi :: proc(c: Diff_Xmi, pos: []string) -> int {
	if !need_positionals(pos, "old_xmi", "new_xmi") do return 2
	old, c1 := load_model_cli(pos[0])
	if c1 != 0 do return c1
	new, c2 := load_model_cli(pos[1])
	if c2 != 0 do return c2
	return diff_and_save(old, new, c.out)
}

cmd_diff_vs_xmi :: proc(c: Diff_Vs_Xmi, pos: []string) -> int {
	if !need_positionals(pos, "reference_xmi", "source_path") do return 2
	old, c1 := load_model_cli(pos[0])
	if c1 != 0 do return c1
	new, c2 := parse_tree(pos[1], c.lang)
	if c2 != 0 do return c2
	core.stamp_snapshot(new)
	return diff_and_save(old, new, c.out)
}

cmd_diff :: proc(c: Diff, pos: []string) -> int {
	if !need_positionals(pos, "old_ref", "new_ref") do return 2
	repo := or_default(c.repo, ".")
	sides: [2]^core.Project
	for ref, i in pos[:2] {
		dir, err := lint.checkout_revision(repo, ref)
		if err != "" {
			err_echo("%s", err)
			return 1
		}
		defer os.remove_all(core.parent_dir(dir))
		target := core.join_path(dir, c.subpath) if c.subpath != "" else dir
		p, code := parse_tree(target, c.lang)
		if code != 0 do return code
		sides[i] = p
	}
	commit, _ := core.run_capture({"git", "rev-parse", strings.concatenate({pos[1], "^{commit}"})}, core.absolute_path(repo))
	info := new(core.Model_Info)
	info^ = core.Model_Info{kind = "snapshot", id = core.new_info_id(), created = core.now_stamp(), author = core.actor(), commit = commit, branch = "" if strings.has_prefix(commit, pos[1]) else pos[1], source = c.subpath}
	sides[1].info = info
	return diff_and_save(sides[0], sides[1], c.out)
}

cmd_info :: proc(c: Info, pos: []string) -> int {
	if !need_positionals(pos, "model") do return 2
	project, code := load_model_cli(pos[0])
	if code != 0 do return code
	if c.format == "json" {
		m := core.new_map()
		core.map_set(m, "info", core.info_json(project.info))
		core.map_set(m, "summary", core.info_summary(project.info))
		core.map_set(m, "classes", i64(core.count_classes(project)))
		echo(core.json_dumps(m, 2))
		return 0
	}
	echo(core.info_summary(project.info))
	echof("%d class(es)", core.count_classes(project))
	if project.info != nil && project.info.rationale != "" do echof("Why: %s", project.info.rationale)
	return 0
}

// ---------- the gate ----------

cmd_init :: proc(c: Init) -> int {
	config := or_default(c.config, ".cdec")
	lang := or_default(c.lang, "python")
	source := or_default(c.source, ".")
	if !core.is_supported_language(lang) do return bad_parameter("unsupported language: %s", lang)
	if !os.exists(source) do err_echo("source %s does not exist; skipping reference snapshot.", source)
	written, err := lint.init_config(config, lang, source, c.force)
	for p in written do echof("wrote %s", p)
	if err != "" {
		err_echo("%s", err)
		return 1
	}
	return 0
}

load_config_cli :: proc(config_dir: string) -> (lint.Project_Config, int) {
	cfg, err := lint.load_project_config(config_dir)
	if err != "" {
		err_echo("%s", err)
		return {}, 2
	}
	return cfg, 0
}

AUTO_ACCEPT_CHOICES :: []string{"rules", "locks", "reference", "all"}

cmd_check :: proc(c: Check) -> int {
	format := or_default(c.format, "human")
	if format != "human" && format != "json" do return bad_parameter("unknown format: %s", format)
	fail_on, fok := lint.parse_fail_on(or_default(c.fail_on, "error"))
	if !fok do return bad_parameter("--fail-on must be error|warning|none, got %s", core.py_repr(c.fail_on))
	accept: [dynamic]string
	for item in split_csv(c.automatic_exceptions) {
		w := strings.to_lower(item)
		if !core.contains_str(AUTO_ACCEPT_CHOICES, w) do return bad_parameter("--automatic-exceptions must be one of rules, locks, reference, all; got %s", core.py_repr(w))
		if w == "all" {
			for x in ([]string{"rules", "locks", "reference"}) do if !core.contains_str(accept[:], x) do append(&accept, x)
		} else if !core.contains_str(accept[:], w) {
			append(&accept, w)
		}
	}
	only := split_csv(c.target)
	if len(only) > 0 && !core.contains_str(accept[:], "locks") do return bad_parameter("--target applies to `--automatic-exceptions locks`")
	config_dir := or_default(c.config, ".cdec")
	cfg, code := load_config_cli(config_dir)
	if code != 0 do return code
	source := core.absolute_path(c.source) if c.source != "" else lint.source_for(cfg, "check")
	snapshot_source := core.absolute_path(c.source) if c.source != "" else lint.source_for(cfg, "snapshots")
	language := or_default(c.lang, cfg.language)
	if !core.is_supported_language(language) do return bad_parameter("unsupported language: %s", language)
	selected := split_csv(c.rules_file)
	rules, rerr := lint.load_rules(config_dir, selected[:])
	if rerr != "" {
		err_echo("%s", rerr)
		return 2
	}
	warn_legacy(config_dir)
	baseline := lint.Baseline_Options{reference = c.reference, base_ref = c.base_ref, repo = or_default(c.repo, ".")}

	if len(accept) > 0 {
		res := lint.accept(accept[:], rules[:], cfg, source, snapshot_source, language, baseline, c.force, only[:])
		for step in res.steps {
			if step.rule_id == "" {
				if step.skipped != "" do echof("--automatic-exceptions %s: %s", step.what, step.skipped)
				for l in step.lines do echo(l)
				continue
			}
			echof("[%s] recording the current state:", step.rule_id)
			if step.skipped != "" do echof("  skipped: %s", step.skipped)
			for l in step.lines do echo(l)
		}
		if res.err != "" {
			err_echo("%s", res.err)
			return 2
		}
		if core.contains_str(accept[:], "rules") {
			echof("--automatic-exceptions rules: recorded %d exception(s) in %s", len(res.grandfathered), res.exceptions_at)
			if len(res.refused) > 0 {
				echof("  %d lock violation(s) were NOT grandfathered — a frozen implementation is accepted with `--automatic-exceptions locks --force`, never as an exception:", len(res.refused))
				for v in res.refused do echof("    - [%s] %s", lint.violation_key(v), v.qualified_name)
			}
		}
		return 0
	}

	head, pcode := parse_tree(source, language)
	if pcode != 0 do return pcode
	report, err := lint.run_check(head, rules[:], cfg, lint.Run_Options{source = source, language = language, baseline = baseline, filtered = true, bypass_locks = c.bypass_locks, bypass_reason = c.bypass_reason})
	if err != "" {
		err_echo("%s", err)
		return 2
	}
	human := lint.report_human(report)
	if format == "human" do fmt.print(human)
	else do echo(core.json_dumps(lint.report_json(report), 2))
	if json_target := or_default(c.json_out, cfg.json_out); json_target != "" {
		core.write_text(json_target, core.json_dumps(lint.report_json(report), 2))
		echof("wrote %s", json_target)
	}
	if log_target := or_default(c.log_out, cfg.log_out); log_target != "" {
		core.write_text(log_target, human)
		echof("wrote %s", log_target)
	}
	return 1 if lint.has_failures(report, fail_on) else 0
}

warn_legacy :: proc(config_dir: string) {
	files := lint.legacy_files(config_dir)
	if len(files) == 0 do return
	names: [dynamic]string
	for f in files do append(&names, core.last_segment(core.to_slash(f), '/'))
	err_echo("note: %s still in %s; `cdec init --migrate` folds them into rules.yaml.", strings.join(names[:], ", "), config_dir)
}

// ---------- the review loop ----------

collect_cli :: proc(config, source, reference, base_ref, repo: string) -> (waivers.Collected, int) {
	collected, err := lint.collect_issues(or_default(config, ".cdec"), source, lint.Baseline_Options{reference = reference, base_ref = base_ref, repo = or_default(repo, ".")})
	if err != "" {
		err_echo("%s", err)
		return {}, 2
	}
	return collected, 0
}

issue_json :: proc(i: waivers.Issue) -> ^core.Map {
	m := core.new_map()
	core.map_set(m, "key", waivers.issue_key(i))
	core.map_set(m, "engine", i.engine)
	core.map_set(m, "rule", i.rule)
	core.map_set(m, "ruleId", i.rule_id)
	core.map_set(m, "qualifiedName", i.qualified_name)
	core.map_set(m, "detail", i.detail)
	core.map_set(m, "message", i.message)
	core.map_set(m, "severity", i.severity)
	core.map_set(m, "file", i.file)
	core.map_set(m, "line", i64(i.line))
	core.map_set(m, "waived", i.waived)
	core.map_set(m, "waivable", i.waivable)
	return lint.sort_keys(m)
}

write_or_echo :: proc(text, out: string) {
	if out == "" {
		fmt.print(text)
		return
	}
	core.write_text(out, text)
	echof("wrote %s", out)
}

cmd_review :: proc(c: Exceptions_Review) -> int {
	format := or_default(c.format, "text")
	if format != "text" && format != "json" do return bad_parameter("unknown format: %s", format)
	collected, code := collect_cli(c.config, c.source, c.reference, c.base_ref, c.repo)
	if code != 0 do return code
	if format == "json" {
		issues: core.List
		for i in collected.issues do if c.all || !i.waived do append(&issues, issue_json(i))
		skipped: core.List
		for s in collected.skipped {
			sm := core.new_map()
			core.map_set(sm, "reason", s[1])
			core.map_set(sm, "rule", s[0])
			append(&skipped, sm)
		}
		m := core.new_map()
		core.map_set(m, "issues", issues)
		core.map_set(m, "skipped", skipped)
		write_or_echo(strings.concatenate({core.json_dumps(m, 2), "\n"}), c.out)
		return 0
	}
	text := waivers.render_review(collected.issues[:], c.all)
	for s in collected.skipped do text = fmt.aprintf("%s# skipped: %s: %s\n", text, s[0], s[1])
	write_or_echo(text, c.out)
	return 0
}

report_apply :: proc(r: waivers.Apply_Result, ledger: string, dry_run: bool) {
	would := "would " if dry_run else ""
	for i in r.allowed {
		detail := fmt.aprintf(" %s", i.detail) if i.detail != "" else ""
		echof("%sallow [%s] %s %s%s", would, waivers.issue_key(i), i.rule, i.qualified_name, detail)
	}
	for w in r.removed do echof("%sremove [%s] %s %s", would, waivers.waiver_key(w), w.rule, w.qualified_name)
	for i in r.already_waived do echof("already allowed: [%s] %s", waivers.issue_key(i), i.qualified_name)
	for k in r.not_waived do err_echo("not currently allowed, nothing to remove: %s", k)
	for k in r.malformed do err_echo("not a valid issue key: %s (expected e.g. V-1A2B3C4D)", core.py_repr(k))
	for k in r.unknown do err_echo("unknown key %s: no issue with that key is being reported. Re-run `cdec check` — the report may be out of date.", k)
	for pair in r.refused do err_echo("%s", pair[1])
	for p in r.problems do err_echo("%s", p)
	if !waivers.apply_changed(r) do echo("no changes to the exceptions list.")
	else if dry_run do echof("dry run — %s not written.", ledger)
	else do echof("wrote %s", ledger)
}

cmd_patch :: proc(c: Exceptions_Patch) -> int {
	text := ""
	if c.file == "-" {
		data, _ := os.read_entire_file_from_file(os.stdin, context.allocator)
		text = string(data)
	} else {
		t, ok := core.read_text(c.file)
		if !ok {
			err_echo("no such file: %s", c.file)
			return 2
		}
		text = t
	}
	decisions := waivers.parse_review(text)
	if len(decisions.allow) == 0 && len(decisions.remove) == 0 && len(decisions.problems) == 0 {
		echo("no [ALLOW] or [REMOVE] marks found — nothing to apply.\nMark a line by adding [ALLOW] anywhere on it.")
		return 0
	}
	collected, code := collect_cli(c.config, c.source, c.reference, c.base_ref, c.repo)
	if code != 0 do return code
	result := waivers.apply_decisions(&collected.store, &collected, decisions, c.reason)
	report_apply(result, collected.ledger_path, c.dry_run)
	if waivers.apply_changed(result) && !c.dry_run do waivers.save_waivers(or_default(c.config, ".cdec"), &collected.store)
	failed := len(result.refused) > 0 || len(result.malformed) > 0 || len(result.problems) > 0 || (len(result.unknown) > 0 && !c.ignore_unknown)
	return 1 if failed else 0
}

cmd_allow :: proc(c: Exceptions_Allow, pos: []string) -> int {
	if !need_positionals(pos, "keys") do return 2
	collected, code := collect_cli(c.config, c.source, c.reference, c.base_ref, c.repo)
	if code != 0 do return code
	result := waivers.allow_keys(&collected.store, &collected, pos, c.reason)
	report_apply(result, collected.ledger_path, c.dry_run)
	if waivers.apply_changed(result) && !c.dry_run do waivers.save_waivers(or_default(c.config, ".cdec"), &collected.store)
	return 1 if len(result.refused) > 0 || len(result.malformed) > 0 || len(result.problems) > 0 || len(result.unknown) > 0 else 0
}

load_store_cli :: proc(config: string) -> (waivers.Store, int) {
	store, err := waivers.load_waivers(or_default(config, ".cdec"))
	if err != "" {
		err_echo("%s", err)
		return {}, 2
	}
	return store, 0
}

cmd_remove :: proc(c: Exceptions_Remove, pos: []string) -> int {
	if !need_positionals(pos, "keys") do return 2
	store, code := load_store_cli(c.config)
	if code != 0 do return code
	result := waivers.remove_keys(&store, pos)
	ledger, _ := waivers.ledger_paths(or_default(c.config, ".cdec"))
	report_apply(result, ledger, c.dry_run)
	if waivers.apply_changed(result) && !c.dry_run do waivers.save_waivers(or_default(c.config, ".cdec"), &store)
	return 1 if len(result.malformed) > 0 || len(result.not_waived) > 0 else 0
}

cmd_list :: proc(c: Exceptions_List) -> int {
	format := or_default(c.format, "human")
	if format != "human" && format != "json" do return bad_parameter("unknown format: %s", format)
	store, code := load_store_cli(c.config)
	if code != 0 do return code
	ledger, _ := waivers.ledger_paths(or_default(c.config, ".cdec"))
	list: [dynamic]waivers.Waiver
	for w in store.waivers do if c.engine == "" || w.engine == c.engine do append(&list, w)
	if format == "json" {
		out: core.List
		for w in list {
			m := core.new_map()
			core.map_set(m, "added", w.added)
			core.map_set(m, "addedBy", w.added_by)
			core.map_set(m, "detail", w.detail)
			core.map_set(m, "engine", w.engine)
			core.map_set(m, "key", waivers.waiver_key(w))
			core.map_set(m, "qualifiedName", w.qualified_name)
			core.map_set(m, "reason", w.reason)
			core.map_set(m, "rule", w.rule)
			append(&out, m)
		}
		echo(core.json_dumps(out, 2))
		return 0
	}
	if len(list) == 0 {
		echof("no exceptions recorded in %s.", ledger)
		return 0
	}
	echof("%d exception(s) in %s:", len(list), ledger)
	slice.stable_sort_by(list[:], waivers.waiver_less)
	for w in list {
		detail := fmt.aprintf(" %s", w.detail) if w.detail != "" else ""
		echof("  - [%s] [%s/%s] %s%s", waivers.waiver_key(w), w.engine, w.rule, w.qualified_name, detail)
		meta: [dynamic]string
		if w.reason != "" do append(&meta, fmt.aprintf("reason: %s", w.reason))
		if w.added != "" do append(&meta, fmt.aprintf("added: %s", w.added))
		if w.added_by != "" do append(&meta, fmt.aprintf("by: %s", w.added_by))
		if len(meta) > 0 do echof("      %s", strings.join(meta[:], ", "))
	}
	return 0
}

cmd_prune :: proc(c: Exceptions_Prune) -> int {
	collected, code := collect_cli(c.config, c.source, c.reference, c.base_ref, c.repo)
	if code != 0 do return code
	stale := waivers.prune(&collected.store, &collected)
	if len(stale) == 0 {
		echo("no stale exceptions.")
		return 0
	}
	echof("%s %d stale exception(s):", "would drop" if c.dry_run else "dropped", len(stale))
	for w in stale {
		detail := fmt.aprintf(" %s", w.detail) if w.detail != "" else ""
		echof("  - [%s] [%s/%s] %s%s", waivers.waiver_key(w), w.engine, w.rule, w.qualified_name, detail)
	}
	if !c.dry_run {
		waivers.save_waivers(or_default(c.config, ".cdec"), &collected.store)
		echof("wrote %s", collected.ledger_path)
	}
	return 0
}

// ---------- the reference ----------

cmd_reference_set :: proc(c: Reference_Set, pos: []string) -> int {
	if !need_positionals(pos, "model") do return 2
	project, code := load_model_cli(pos[0])
	if code != 0 do return code
	config := or_default(c.config, ".cdec")
	cfg, cerr := lint.load_project_config(config)
	has_cfg := cerr == ""
	ref := c.reference
	if ref == "" do ref = lint.reference_path(cfg) if has_cfg else core.join_path(config, lint.REFERENCE_FILENAME)
	project.info = core.declare_goal(project.info, lint.source_for(cfg, "proposals") if has_cfg else "", c.title, c.message)
	if save_model_cli(project, ref) != 0 do return 1
	echof("locked %s as target architecture -> %s (%d classes)", pos[0], ref, core.count_classes(project))
	echof("  %s", core.info_summary(project.info))
	return 0
}

// What is lockable, what is tagged, what the ledger records.
cmd_locks :: proc(c: Locks) -> int {
	config := or_default(c.config, ".cdec")
	cfg, cerr := lint.load_project_config(config)
	has_cfg := cerr == ""
	source := core.absolute_path(c.source) if c.source != "" else (lint.source_for(cfg, "check") if has_cfg else "")
	lang := or_default(c.lang, cfg.language if has_cfg else "")
	if source == "" || lang == "" do return bad_parameter("no source given and none found in .cdec/rules.yaml; pass --source and --lang.")
	opts := lock.Options{}
	if rules, rerr := lint.load_rules(config); rerr == "" {
		for r in rules {
			if r.type_name != "implementation-locks" do continue
			o, oerr := lint.lock_options(r)
			if oerr == "" do opts = o
			break
		}
	}
	ledger, lerr := lock.load_locks(config)
	if lerr != "" {
		err_echo("%s", lerr)
		return 2
	}
	targets, terr := lock.collect_targets(source, lang, opts)
	if terr != "" {
		err_echo("%s", terr)
		return 1
	}
	tagged, baselined := 0, 0
	names: map[string]bool
	for t in targets {
		names[t.target] = true
		is_tagged := lock.is_locked_target(t, opts.patterns)
		entry, is_recorded := ledger.entries[t.target]
		if is_tagged do tagged += 1
		if is_recorded do baselined += 1
		if !c.all && !is_tagged && !is_recorded do continue
		state := "locked" if is_recorded && is_tagged else ("TAGGED, NOT RECORDED" if is_tagged else ("recorded, tag gone" if is_recorded else "lockable"))
		digest := fmt.aprintf("  %s", entry.digest[:12]) if is_recorded else ""
		echof("  %-8s %s — %s:%d  [%s]%s", t.kind, t.target, t.file, t.line, state, digest)
	}
	stale := 0
	for k in ledger.keys {
		if k in names do continue
		stale += 1
		echof("  STALE    %s — in the ledger, no longer in the source", k)
	}
	echof("%d lockable, %d tagged, %d recorded, %d stale.", len(targets), tagged, baselined, stale)
	return 0
}

// ---------- the engine commands of the Python bridge ----------
//
// `cdec model|findings|lockables|abstractions SOURCE [FOLDER ...] --lang L` print JSON
// on stdout. With folders, only they are read, and SOURCE is the root of the locations. An
// error is a message on stderr and exit 1; exit 3 means that the language has
// no lock fingerprinter.

engine_model :: proc(c: Model, pos: []string) -> int {
	if !need_positionals(pos, "source") do return 2
	project, err := langs.parse_source(pos[0], c.lang)
	if err != "" {
		err_echo("%s", err)
		return 1
	}
	echo(core.json_dumps(core.project_to_json(project), -1))
	return 0
}

engine_findings :: proc(c: Findings, pos: []string) -> int {
	if !need_positionals(pos, "source") do return 2
	found, err := langs.enforce(pos[0], c.lang)
	if err != "" {
		err_echo("%s", err)
		return 1
	}
	out: core.List
	for f in found {
		m := core.new_map()
		core.map_set(m, "rule", f.rule)
		core.map_set(m, "qualified_name", f.qualified_name)
		core.map_set(m, "message", f.message)
		core.map_set(m, "file", f.file)
		core.map_set(m, "line", i64(f.line))
		core.map_set(m, "detail", f.detail)
		append(&out, m)
	}
	echo(core.json_dumps(out, -1))
	return 0
}

engine_abstractions :: proc(c: Abstractions, pos: []string) -> int {
	if !need_positionals(pos, "source") do return 2
	threshold := abstraction.DEFAULT_THRESHOLD
	min_tokens := abstraction.DEFAULT_MIN_TOKENS
	if c.threshold != "" {
		v, ok := strconv.parse_f64(c.threshold)
		if !ok {
			err_echo("--threshold: not a number: %s", c.threshold)
			return 2
		}
		threshold = v
	}
	if c.min_tokens != "" {
		v, ok := strconv.parse_int(c.min_tokens)
		if !ok {
			err_echo("--min-tokens: not an integer: %s", c.min_tokens)
			return 2
		}
		min_tokens = v
	}
	rows, err := abstraction.find_candidates(pos[0], c.lang, threshold, min_tokens)
	if err != "" {
		err_echo("%s", err)
		return 1
	}
	echo(core.json_dumps(abstraction.rows_to_json(rows[:]), -1))
	return 0
}

engine_lockables :: proc(c: Lockables, pos: []string) -> int {
	if !need_positionals(pos, "source") do return 2
	targets, ok := langs.collect_lockables(pos[0], c.lang, c.include_docstrings)
	if !ok {
		err_echo("implementation locks support python, csharp, odin, lua and julia; got %s. Implementation freezing needs an AST fingerprinter for the language.", core.py_repr(c.lang))
		return 3
	}
	out: core.List
	for t in targets {
		m := core.new_map()
		core.map_set(m, "target", t.target)
		core.map_set(m, "kind", t.kind)
		core.map_set(m, "digest", t.digest)
		core.map_set(m, "algo", t.algo)
		core.map_set(m, "file", t.file)
		core.map_set(m, "line", i64(t.line))
		core.map_set(m, "declared", t.declared)
		params := core.new_map()
		for k, i in t.params.keys do core.map_set(params, k, t.params.values[i])
		core.map_set(m, "params", params)
		append(&out, m)
	}
	echo(core.json_dumps(out, -1))
	return 0
}
