// The front and back halves of `cdec check` (`lint/pipeline.py`,
// `waivers/collect.py`, `_apply_automatic_exceptions` of the CLI). The CLI and
// the MCP server both call these, so their keys and reports agree.
package lint

import "core:fmt"
import "core:os"
import "core:strings"
import "cdec:core"
import "cdec:langs"
import "cdec:lock"
import "cdec:waivers"

// Copy the tree at a git revision into a new temporary folder (`git archive`
// and `tar`, so the working tree is never touched).
checkout_revision :: proc(repo, ref: string) -> (dir: string, err: string) {
	commit, ok := core.run_capture({"git", "rev-parse", "--verify", strings.concatenate({ref, "^{commit}"})}, core.absolute_path(repo))
	if !ok do return "", fmt.aprintf("git: unknown revision %s in %s", core.py_repr(ref), repo)
	tmp_root, terr := os.temp_directory(context.allocator)
	if terr != nil do return "", "no temporary folder"
	base, merr := os.make_directory_temp(tmp_root, "cdec-check-*", context.allocator)
	if merr != nil do return "", "cannot create a temporary folder"
	tar := core.join_path(base, "tree.tar")
	if _, aok := core.run_capture({"git", "archive", "--format=tar", "-o", tar, commit}, core.absolute_path(repo)); !aok do return "", fmt.aprintf("git archive %s failed", ref)
	dest := core.join_path(base, "base")
	os.make_directory_all(dest)
	if _, xok := core.run_capture({"tar", "-xf", tar, "-C", dest}); !xok do return "", "tar could not unpack the revision"
	os.remove(tar)
	return dest, ""
}

Baseline_Options :: struct {
	reference: string, // explicit --reference
	base_ref:  string, // explicit --base-ref
	repo:      string,
}

// (project for the rules, has_diff, the old side). With no baseline the
// project is the head itself and the diff-scope rules are skipped.
resolve_baseline :: proc(head: ^core.Project, lang: string, cfg: Project_Config, opts: Baseline_Options) -> (annotated: ^core.Project, has_diff: bool, base: ^core.Project, err: string) {
	if opts.base_ref != "" {
		dir, cerr := checkout_revision(opts.repo if opts.repo != "" else ".", opts.base_ref)
		defer if dir != "" do os.remove_all(core.parent_dir(dir))
		if cerr != "" do return nil, false, nil, cerr
		b, perr := langs.parse_source(dir, lang)
		if perr != "" do return nil, false, nil, perr
		a, derr := core.diff_projects(b, head)
		if derr != "" do return nil, false, nil, derr
		return a, true, b, ""
	}
	ref := opts.reference
	if ref == "" do ref = cfg.reference
	if ref == "" {
		candidate := core.join_path(cfg.config_dir, REFERENCE_FILENAME)
		if core.is_file(candidate) do ref = candidate
	}
	if ref != "" && core.is_file(ref) {
		b, lerr := core.load_model(ref)
		if lerr != "" do return nil, false, nil, lerr
		a, derr := core.diff_projects(b, head)
		if derr != "" do return nil, false, nil, derr
		return a, true, b, ""
	}
	return head, false, nil, ""
}

Run_Options :: struct {
	source:        string, // the tree; "" when `head` is a model
	language:      string,
	baseline:      Baseline_Options,
	filtered:      bool, // apply the recorded exceptions
	bypass_locks:  bool,
	bypass_reason: string,
}

// The back half of `cdec check`: resolve the baseline and run the rules.
run_check :: proc(head: ^core.Project, rules: []Rule, cfg: Project_Config, opts: Run_Options) -> (Report, string) {
	annotated, has_diff, base, err := resolve_baseline(head, opts.language, cfg, opts.baseline)
	if err != "" do return {}, err
	store: waivers.Store
	exceptions: ^waivers.Store = nil
	if opts.filtered {
		s, werr := waivers.load_waivers(cfg.config_dir)
		if werr != "" do return {}, werr
		store = s
		exceptions = &store
	}
	ref := opts.baseline.reference if opts.baseline.reference != "" else reference_path(cfg)
	return run_checks(rules, Check_Inputs{project = annotated, has_diff = has_diff, baseline = base, source = opts.source, language = opts.language, config_dir = cfg.config_dir, reference_path = ref, exceptions = exceptions, bypass_locks = opts.bypass_locks, bypass_reason = opts.bypass_reason}), ""
}

// Every issue `cdec check` reports, accepted ones flagged (`collect_issues`).
collect_issues :: proc(config_dir: string, source_override: string, baseline: Baseline_Options) -> (out: waivers.Collected, err: string) {
	cfg, cerr := load_project_config(config_dir)
	if cerr != "" do return {}, cerr
	source := core.absolute_path(source_override) if source_override != "" else source_for(cfg, "check")
	rules_file, _ := waivers.ledger_paths(config_dir)
	store, werr := waivers.load_waivers(config_dir)
	if werr != "" do return {}, werr
	out.store = store
	out.ledger_path = rules_file
	head, perr := langs.parse_source(source, cfg.language)
	if perr != "" do return {}, perr
	rules, rerr := load_rules(config_dir)
	if rerr != "" do return {}, rerr
	report, runerr := run_check(head, rules[:], cfg, Run_Options{source = source, language = cfg.language, baseline = baseline, filtered = false})
	if runerr != "" do return {}, runerr
	skipped_ids: [dynamic]string
	for s in report.skipped {
		append(&skipped_ids, s[0])
		append(&out.skipped, s)
	}
	for r in rules {
		if core.contains_str(skipped_ids[:], r.rule_id) do continue
		append(&out.rules_ran, r.rule_id)
		e := rule_engines(r.type_name)
		if !core.contains_str(out.engines_ran[:], e) do append(&out.engines_ran, e)
	}
	for v in report.violations {
		issue := waivers.new_issue(waivers.Issue{engine = v.key_engine, rule = v.key_rule if v.key_rule != "" else v.rule_id, rule_id = v.rule_id, qualified_name = v.qualified_name, detail = v.signature, message = v.message, severity = SEVERITY_NAMES[v.severity], waivable = v.waivable})
		if l, ok := v.location.?; ok {
			issue.file = l.file
			issue.line = l.start_line
		}
		if !core.contains_str(out.engines_ran[:], issue.engine) do append(&out.engines_ran, issue.engine)
		if issue.waivable && waivers.store_has(&out.store, waivers.issue_key(issue)) {
			issue.waived = true
			if w, has := waivers.store_get(&out.store, waivers.issue_key(issue)); has do issue.waiver_reason = w.reason
		}
		append(&out.issues, issue)
	}
	return out, ""
}

// ---------- accepting the current state ----------

// Write the model of the source to the reference file. The reference is the
// baseline of every `scope: diff` rule, so it needs no reference rule.
snapshot_reference :: proc(source, lang, path: string) -> (^core.Project, string) {
	project, err := langs.parse_source(source, lang)
	if err != "" do return nil, err
	core.stamp_snapshot(project)
	if serr := core.save_model(project, path); serr != "" do return nil, serr
	return project, ""
}

// The baseline hook of the rules that carry one of their own (locks, the
// reference). Returns the lines to print.
accept_current_state :: proc(r: Rule, ctx: ^Context, force := false, only: []string = nil) -> (lines: [dynamic]string, skipped: string) {
	switch r.type_name {
	case "reference-architecture":
		if ctx.source == "" || ctx.language == "" do return {}, "no source tree resolved"
		path, perr := rule_reference_path(r, ctx)
		if perr != "" do return {}, perr
		project, err := langs.parse_source(ctx.source, ctx.language)
		if err != "" do return {}, err
		if serr := core.save_model(project, path); serr != "" do return {}, serr
		append(&lines, fmt.aprintf("  wrote %s (%d class(es) snapshotted from %s)", path, core.count_classes(project), ctx.source))
	case "implementation-locks":
		if s := lock_inputs(ctx); s != "" do return {}, s
		opts, oerr := lock_options(r)
		if oerr != "" do return {}, oerr
		ledger, lerr := lock.load_locks(ctx.config_dir)
		if lerr != "" do return {}, lerr
		updated, result, uerr := lock.update_locks(ctx.source, ctx.language, ledger, opts, only, force)
		if uerr != "" do return {}, uerr
		for e in result.added do append(&lines, fmt.aprintf("  + locked   %s  (%s, %s)", e.target, e.kind, e.digest[:12]))
		for e in result.updated do append(&lines, fmt.aprintf("  ~ rebased  %s  (%s, %s)", e.target, e.kind, e.digest[:12]))
		for e in result.removed do append(&lines, fmt.aprintf("  - released %s", e.target))
		for b in result.blocked do append(&lines, fmt.aprintf("  ! CHANGED  %s — left untouched; re-run with --force to accept it as the new baseline (a lead's call).", b.target))
		for s in result.stale do append(&lines, fmt.aprintf("  ! STALE    %s — still locked but its element is gone or has lost its tag; restore it, or drop it with --force.", s.target))
		if lock.update_changed(result) {
			path, werr := lock.write_locks(ctx.config_dir, &updated)
			if werr != "" do return lines, werr
			append(&lines, fmt.aprintf("  wrote %d lock(s) to %s", len(updated.keys), path))
		} else if len(only) > 0 && len(lines) == 0 && result.unchanged == 0 {
			append(&lines, fmt.aprintf("  no locked element matches --target %s; nothing to write.", strings.join(only, ", ")))
		} else if len(lines) == 0 {
			append(&lines, "  every lock is already recorded; nothing to write.")
		}
	}
	return lines, ""
}

// A context for the baselining hooks, which read the source themselves.
accept_context :: proc(source, language, config_dir, reference_path: string) -> ^Context {
	ctx := new(Context)
	ctx.project = core.new_project(language if language != "" else "python")
	ctx.source = source
	ctx.language = language
	ctx.config_dir = config_dir
	ctx.reference_path = reference_path
	return ctx
}

Accept_Step :: struct {
	what:    string, // reference | locks | rules
	rule_id: string, // "" for the step that needs no rule
	lines:   [dynamic]string,
	skipped: string,
}

Accept_Result :: struct {
	steps:          [dynamic]Accept_Step,
	grandfathered:  [dynamic]Violation,
	refused:        [dynamic]Violation, // lock violations, never exceptions
	exceptions_at:  string,
	err:            string,
}

// `cdec check --automatic-exceptions`. The reference and the locks settle
// first; then the checks run again and only what is still reported becomes
// an exception.
accept :: proc(what: []string, rules: []Rule, cfg: Project_Config, source, snapshot_source, language: string, baseline: Baseline_Options, force: bool, only: []string) -> Accept_Result {
	res: Accept_Result
	ref := baseline.reference if baseline.reference != "" else reference_path(cfg)
	for step in ([][2]string{{"reference", "reference-architecture"}, {"locks", "implementation-locks"}}) {
		if !core.contains_str(what, step[0]) do continue
		of_type: [dynamic]Rule
		for r in rules do if r.type_name == step[1] do append(&of_type, r)
		step_source := snapshot_source if step[0] == "reference" else source
		if len(of_type) == 0 && step[0] == "reference" {
			project, err := snapshot_reference(step_source, language, ref)
			s := Accept_Step{what = "reference"}
			if err != "" do s.skipped = err
			else do append(&s.lines, fmt.aprintf("wrote %s (%d class(es) snapshotted from %s)", ref, core.count_classes(project), step_source))
			append(&res.steps, s)
			continue
		}
		if len(of_type) == 0 {
			append(&res.steps, Accept_Step{what = step[0], skipped = fmt.aprintf("no `%s` rule in rules.yaml, nothing to record.", step[1])})
			continue
		}
		for r in of_type {
			ctx := accept_context(step_source, language, cfg.config_dir, ref)
			lines, skipped := accept_current_state(r, ctx, force, only if step[0] == "locks" else nil)
			append(&res.steps, Accept_Step{what = step[0], rule_id = r.rule_id, lines = lines, skipped = skipped})
		}
	}
	if core.contains_str(what, "rules") {
		head, perr := langs.parse_source(source, language)
		if perr != "" {
			res.err = perr
			return res
		}
		report, rerr := run_check(head, rules, cfg, Run_Options{source = source, language = language, baseline = baseline, filtered = false})
		if rerr != "" {
			res.err = rerr
			return res
		}
		for v in report.violations {
			if v.waivable do append(&res.grandfathered, v)
			else do append(&res.refused, v)
		}
		path, werr := write_baseline(cfg.config_dir, res.grandfathered[:])
		if werr != "" do res.err = werr
		res.exceptions_at = path
	}
	return res
}
