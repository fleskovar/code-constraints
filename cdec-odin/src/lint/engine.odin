// `run_checks` and the report (`lint/engine.py`, `lint/report.py`,
// `lint/baseline.py`).
package lint

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"
import "cdec:waivers"

Report :: struct {
	violations:    [dynamic]Violation,
	suppressed:    [dynamic]Violation,
	skipped:       [dynamic][2]string, // (rule id, reason)
	bypassed:      [dynamic]Violation,
	bypass_reason: string,
}

Check_Inputs :: struct {
	project:        ^core.Project, // annotated when has_diff
	has_diff:       bool,
	baseline:       ^core.Project, // the old side, or nil
	source:         string,
	language:       string,
	config_dir:     string,
	reference_path: string,
	exceptions:     ^waivers.Store, // nil = no filter
	bypass_locks:   bool,
	bypass_reason:  string,
}

run_checks :: proc(rules: []Rule, in_: Check_Inputs) -> Report {
	ctx := build_context(in_.project, in_.has_diff, in_.baseline, in_.source, in_.language, in_.config_dir, in_.reference_path)
	report: Report
	raw: [dynamic]Violation
	for r in rules {
		if r.scope == "diff" && !in_.has_diff {
			append(&report.skipped, [2]string{r.rule_id, "no baseline available; diff-scope rule skipped"})
			continue
		}
		found, skipped := check_rule(r, ctx)
		if skipped != "" {
			append(&report.skipped, [2]string{r.rule_id, skipped})
			continue
		}
		for v in found do append(&raw, v)
	}
	for v in raw {
		if in_.exceptions != nil && v.waivable && waivers.store_has(in_.exceptions, violation_key(v)) {
			append(&report.suppressed, v)
		} else if in_.bypass_locks && v.key_engine == "lock" {
			append(&report.bypassed, v)
		} else {
			append(&report.violations, v)
		}
	}
	if len(report.bypassed) > 0 do report.bypass_reason = in_.bypass_reason
	return report
}

parse_fail_on :: proc(s: string) -> (Severity, bool) {
	switch s {
	case "error":
		return .Error, true
	case "warning":
		return .Warning, true
	case "none", "off":
		return .Off, true
	}
	return .Error, false
}

has_failures :: proc(r: Report, fail_on: Severity) -> bool {
	for v in r.violations {
		switch fail_on {
		case .Off:
			return false
		case .Warning:
			if v.severity == .Error || v.severity == .Warning do return true
		case .Error:
			if v.severity == .Error do return true
		}
	}
	return false
}

count_severity :: proc(vs: []Violation, s: Severity) -> int {
	n := 0
	for v in vs do if v.severity == s do n += 1
	return n
}

report_human :: proc(r: Report) -> string {
	lines: [dynamic]string
	if len(r.bypassed) > 0 {
		bar := strings.repeat("!", 72)
		append(&lines, bar)
		append(&lines, "cdec check: LOCKS BYPASSED — frozen implementations were NOT enforced.")
		if r.bypass_reason != "" do append(&lines, fmt.aprintf("          reason: %s", r.bypass_reason))
		append(&lines, fmt.aprintf("          %d lock violation(s) suppressed:", len(r.bypassed)))
		sorted := slice.clone(r.bypassed[:])
		slice.stable_sort_by(sorted, proc(a, b: Violation) -> bool {return a.qualified_name < b.qualified_name})
		for v in sorted do append(&lines, fmt.aprintf("            - [%s] %s", violation_key(v), v.qualified_name))
		append(&lines, bar)
		append(&lines, "")
	}
	if len(r.violations) == 0 {
		append(&lines, "cdec check: no violations.")
	} else {
		ids: [dynamic]string
		for v in r.violations do if !core.contains_str(ids[:], v.rule_id) do append(&ids, v.rule_id)
		slice.sort(ids[:])
		for id in ids {
			group: [dynamic]Violation
			for v in r.violations do if v.rule_id == id do append(&group, v)
			append(&lines, fmt.aprintf("[%s] (%s)", id, SEVERITY_NAMES[group[0].severity]))
			if !group[0].waivable do append(&lines, "  NOT EXCEPTABLE: a frozen implementation changes only via `cdec check --automatic-exceptions locks --force`.")
			for v in group {
				loc := ""
				if l, ok := v.location.?; ok do loc = fmt.aprintf(" — %s:%d", l.file, l.start_line)
				// `str.splitlines()`: no empty piece after a final newline.
				msg_lines := strings.split_lines(strings.trim_suffix(v.message, "\n"))
				if v.message == "" do msg_lines = {""}
				append(&lines, fmt.aprintf("  - [%s] %s%s: %s", violation_key(v), v.qualified_name, loc, msg_lines[0]))
				for cont in msg_lines[1:] do append(&lines, fmt.aprintf("      %s", cont) if cont != "" else "")
			}
			append(&lines, "")
		}
	}
	if len(r.suppressed) > 0 do append(&lines, fmt.aprintf("(%d violation(s) silenced by an exception / ignore.)", len(r.suppressed)))
	for s in r.skipped do append(&lines, fmt.aprintf("[skipped] %s: %s", s[0], s[1]))
	append(&lines, fmt.aprintf("Summary: %d error(s), %d warning(s).", count_severity(r.violations[:], .Error), count_severity(r.violations[:], .Warning)))
	for v in r.violations {
		if !v.waivable do continue
		// Commented: this text is handed back to `cdec exceptions patch`.
		append(&lines, fmt.aprintf("# To accept any of these as known-and-allowed, quote its key:\n#   cdec exceptions allow %s --reason \"why\"\n# Or mark them in bulk: add [ALLOW] to a line of this report and\n# apply it with `cdec exceptions patch --file <report>`.", violation_key(v)))
		break
	}
	return strings.concatenate({strings.join(lines[:], "\n"), "\n"})
}

violation_json :: proc(v: Violation) -> ^core.Map {
	m := core.new_map()
	core.map_set(m, "key", violation_key(v))
	core.map_set(m, "rule_id", v.rule_id)
	core.map_set(m, "engine", v.key_engine)
	core.map_set(m, "severity", SEVERITY_NAMES[v.severity])
	core.map_set(m, "qualified_name", v.qualified_name)
	core.map_set(m, "message", v.message)
	core.map_set(m, "waivable", v.waivable)
	if v.key_rule != "" do core.map_set(m, "rule", v.key_rule)
	if v.signature != "" do core.map_set(m, "signature", v.signature)
	if l, ok := v.location.?; ok {
		lm := core.new_map()
		core.map_set(lm, "file", l.file)
		core.map_set(lm, "start_line", i64(l.start_line))
		core.map_set(lm, "end_line", i64(l.end_line))
		core.map_set(m, "location", lm)
	}
	return sort_keys(m)
}

// `json.dump(..., sort_keys=True)`, recursively.
sort_keys :: proc(m: ^core.Map) -> ^core.Map {
	out := core.new_map()
	keys := core.sorted_strings(m.keys[:])
	for k in keys {
		v, _ := core.map_get(m, k)
		if sub := core.as_map(v); sub != nil do v = sort_keys(sub)
		if l, ok := v.(core.List); ok {
			nl: core.List
			for x in l {
				if sm := core.as_map(x); sm != nil do append(&nl, sort_keys(sm))
				else do append(&nl, x)
			}
			v = nl
		}
		core.map_set(out, k, v)
	}
	return out
}

report_json :: proc(r: Report) -> ^core.Map {
	list :: proc(vs: []Violation) -> core.List {
		l: core.List
		for v in vs do append(&l, violation_json(v))
		return l
	}
	m := core.new_map()
	core.map_set(m, "violations", list(r.violations[:]))
	core.map_set(m, "suppressed", list(r.suppressed[:]))
	core.map_set(m, "bypassed", list(r.bypassed[:]))
	skipped: core.List
	for s in r.skipped {
		sm := core.new_map()
		core.map_set(sm, "rule_id", s[0])
		core.map_set(sm, "reason", s[1])
		append(&skipped, sm)
	}
	core.map_set(m, "skipped", skipped)
	summary := core.new_map()
	core.map_set(summary, "errors", i64(count_severity(r.violations[:], .Error)))
	core.map_set(summary, "warnings", i64(count_severity(r.violations[:], .Warning)))
	core.map_set(summary, "suppressed", i64(len(r.suppressed)))
	core.map_set(summary, "skipped", i64(len(r.skipped)))
	core.map_set(summary, "bypassed", len(r.bypassed) > 0)
	core.map_set(summary, "bypass_reason", r.bypass_reason)
	core.map_set(m, "summary", summary)
	return sort_keys(m)
}

// Grandfather `violations` as the accepted set (`--automatic-exceptions
// rules`). Locks are never recorded. A reason already recorded is kept.
write_baseline :: proc(config_dir: string, violations: []Violation) -> (string, string) {
	store, err := waivers.load_waivers(config_dir)
	if err != "" do return "", err
	stamp := core.now_stamp()
	next: [dynamic]waivers.Waiver
	for v in violations {
		if !v.waivable do continue
		w := waivers.Waiver{engine = v.key_engine, rule = v.key_rule if v.key_rule != "" else v.rule_id, qualified_name = v.qualified_name, detail = v.signature, added = stamp}
		if old, ok := waivers.store_get(&store, violation_key(v)); ok {
			w.reason, w.added_by = old.reason, old.added_by
			if old.added != "" do w.added = old.added
		}
		append(&next, w)
	}
	store.waivers = next
	return waivers.save_waivers(config_dir, &store)
}
