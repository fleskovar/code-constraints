// The review loop (`waivers/`): the `exceptions:` ledger of
// `.cdec/rules.yaml`, the engine-neutral `Issue`, the markable review file and
// the operations that apply decisions. Engine-agnostic: plain strings only.
package waivers

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"

WAIVABLE_ENGINES :: []string{"check", "enforce", "reference"}

Waiver :: struct {
	engine:         string,
	rule:           string,
	qualified_name: string,
	detail:         string,
	reason:         string,
	added:          string,
	added_by:       string,
}

waiver_key :: proc(w: Waiver) -> string {
	return core.make_key(w.engine, w.rule, w.qualified_name, w.detail)
}

Store :: struct {
	waivers:    [dynamic]Waiver,
	// Hand-written keys that disagree with their tuple: honoured for
	// matching, never written back.
	extra_keys: [dynamic]string,
}

store_get :: proc(s: ^Store, key: string) -> (Waiver, bool) {
	for w in s.waivers do if waiver_key(w) == key do return w, true
	return {}, false
}

store_has :: proc(s: ^Store, key: string) -> bool {
	if _, ok := store_get(s, key); ok do return true
	return core.contains_str(s.extra_keys[:], key)
}

store_add :: proc(s: ^Store, w: Waiver) -> bool {
	key := waiver_key(w)
	if _, ok := store_get(s, key); ok do return false
	append(&s.waivers, w)
	remove_extra(s, key)
	return true
}

@(private = "file")
remove_extra :: proc(s: ^Store, key: string) {
	for k, i in s.extra_keys {
		if k == key {
			ordered_remove(&s.extra_keys, i)
			return
		}
	}
}

// Drop the waiver with this key. `found` is false when nothing had it.
store_remove :: proc(s: ^Store, key: string) -> (w: Waiver, real: bool, found: bool) {
	for x, i in s.waivers {
		if waiver_key(x) == key {
			remove_extra(s, key)
			ordered_remove(&s.waivers, i)
			return x, true, true
		}
	}
	if core.contains_str(s.extra_keys[:], key) {
		remove_extra(s, key)
		return {}, false, true
	}
	return {}, false, false
}

// (rules.yaml, legacy baseline.yaml)
ledger_paths :: proc(config_dir: string) -> (string, string) {
	s := core.path_suffix(config_dir)
	if s == ".yaml" || s == ".yml" do return config_dir, ""
	return core.join_path(config_dir, core.RULES_FILENAME), core.join_path(config_dir, "baseline.yaml")
}

load_waivers :: proc(config_dir: string) -> (store: Store, err: string) {
	rules_file, legacy := ledger_paths(config_dir)
	for path in ([]string{rules_file, legacy}) {
		if path == "" || !core.is_file(path) do continue
		doc, derr := core.load_document(path)
		if derr != "" do return {}, derr
		if entries, ok := core.map_get(doc, "exceptions"); ok && !core.is_null(entries) {
			list, is_list := entries.(core.List)
			if !is_list do return {}, fmt.aprintf("%s: 'exceptions' must be a list", path)
			for item, i in list {
				m := core.as_map(item)
				if m == nil do return {}, fmt.aprintf("%s: exceptions[%d] must be a mapping", path, i)
				w := Waiver{engine = core.get_str(m, "engine", "check"), rule = core.get_str(m, "rule"), qualified_name = core.get_str_keep(m, "qualified_name"), detail = core.get_str(m, "detail"), reason = core.get_str(m, "reason"), added = core.get_str(m, "added"), added_by = core.get_str(m, "added_by")}
				store_add(&store, w)
				honour_key(&store, m, w)
			}
		}
		// The legacy shape: one rule-keyed map per engine.
		Legacy :: struct {
			engine, section, detail_field: string,
		}
		for lg in ([]Legacy{{"check", "violations", "signature"}, {"enforce", "findings", "detail"}}) {
			sv, _ := core.map_get(doc, lg.section)
			sm := core.as_map(sv)
			if sm == nil do continue
			for rule, i in sm.keys {
				items, is_list := sm.values[i].(core.List)
				if !is_list do continue
				for item in items {
					m := core.as_map(item)
					if m == nil do continue
					w := Waiver{engine = lg.engine, rule = rule, qualified_name = core.get_str_keep(m, "qualified_name"), detail = core.get_str(m, lg.detail_field), reason = core.get_str(m, "reason"), added = core.get_str(m, "added"), added_by = core.get_str(m, "added_by")}
					store_add(&store, w)
					honour_key(&store, m, w)
				}
			}
		}
	}
	return store, ""
}

@(private = "file")
honour_key :: proc(s: ^Store, m: ^core.Map, w: Waiver) {
	recorded := strings.to_upper(strings.trim_space(core.get_str(m, "key")))
	if recorded != "" && recorded != waiver_key(w) && !core.contains_str(s.extra_keys[:], recorded) do append(&s.extra_keys, recorded)
}

// Write the `exceptions:` section, sorted. Returns the file written.
save_waivers :: proc(config_dir: string, s: ^Store) -> (path: string, err: string) {
	rules_file, _ := ledger_paths(config_dir)
	sorted := slice.clone(s.waivers[:])
	slice.stable_sort_by(sorted, waiver_less)
	list: core.List
	for w in sorted {
		m := core.new_map()
		core.map_set(m, "key", waiver_key(w))
		core.map_set(m, "engine", w.engine)
		core.map_set(m, "rule", w.rule)
		core.map_set(m, "qualified_name", w.qualified_name)
		if w.detail != "" do core.map_set(m, "detail", w.detail)
		if w.reason != "" do core.map_set(m, "reason", w.reason)
		if w.added != "" do core.map_set(m, "added", w.added)
		if w.added_by != "" do core.map_set(m, "added_by", w.added_by)
		append(&list, m)
	}
	return rules_file, core.write_sections(rules_file, {"exceptions"}, {list})
}

waiver_less :: proc(a, b: Waiver) -> bool {
	if a.engine != b.engine do return a.engine < b.engine
	if a.rule != b.rule do return a.rule < b.rule
	if a.qualified_name != b.qualified_name do return a.qualified_name < b.qualified_name
	return a.detail < b.detail
}

// ---------- issues ----------

Issue :: struct {
	engine:         string,
	rule:           string,
	qualified_name: string,
	detail:         string,
	message:        string,
	severity:       string,
	file:           string,
	line:           int,
	rule_id:        string,
	waivable:       bool,
	waived:         bool,
	waiver_reason:  string,
}

issue_key :: proc(i: Issue) -> string {
	return core.make_key(i.engine, i.rule, i.qualified_name, i.detail)
}

issue_location :: proc(i: Issue) -> string {
	if i.file == "" do return ""
	if i.line != 0 do return fmt.aprintf("%s:%d", i.file, i.line)
	return i.file
}

// The engine decides what may be waived: locks never.
new_issue :: proc(i: Issue) -> Issue {
	out := i
	if out.rule_id == "" do out.rule_id = out.rule
	if !core.contains_str(WAIVABLE_ENGINES, out.engine) do out.waivable = false
	return out
}

not_waivable_message :: proc(i: Issue) -> string {
	key := issue_key(i)
	if i.engine == "lock" {
		return fmt.aprintf("%s is a lock violation on '%s', and locks cannot be accepted as exceptions. A frozen implementation may only change with a lead's approval, which leaves a reviewable diff on the `locks:` section of .cdec/rules.yaml:\n    cdec check --automatic-exceptions locks --force\nTo drop the lock entirely, delete its @locked tag from the source and re-run that command.", key, i.qualified_name)
	}
	return fmt.aprintf("%s: issues from engine %s cannot be accepted.", key, core.py_repr(i.engine))
}

// Everything `cdec check` reports now, accepted issues included.
Collected :: struct {
	issues:      [dynamic]Issue,
	store:       Store,
	ledger_path: string,
	rules_ran:   [dynamic]string,
	engines_ran: [dynamic]string,
	skipped:     [dynamic][2]string,
}

// ---------- the review file ----------

Decision :: struct {
	key:    string,
	reason: string,
}

Decisions :: struct {
	allow, remove: [dynamic]Decision,
	problems:      [dynamic]string,
}

// `\[\s*(ALLOW|REMOVE|UNALLOW|DENY)\s*(?::\s*([^\]]*?))?\s*\]`, case-insensitive.
@(private = "file")
find_marker :: proc(line: string, words: []string) -> (found: bool, reason: string) {
	upper := strings.to_upper(line, context.temp_allocator)
	i := 0
	for i < len(line) {
		open := strings.index_byte(line[i:], '[')
		if open < 0 do return false, ""
		open += i
		j := open + 1
		for j < len(line) && strings.is_space(rune(line[j])) do j += 1
		for w in words {
			if !strings.has_prefix(upper[j:], w) do continue
			k := j + len(w)
			for k < len(line) && strings.is_space(rune(line[k])) do k += 1
			if k < len(line) && line[k] == ']' do return true, ""
			if k < len(line) && line[k] == ':' {
				close := strings.index_byte(line[k:], ']')
				if close >= 0 do return true, strings.trim_space(line[k + 1:k + close])
			}
		}
		i = open + 1
	}
	return false, ""
}

parse_review :: proc(text: string) -> Decisions {
	out: Decisions
	for raw, i in strings.split_lines(text) {
		line := strings.trim_space(raw)
		if line == "" || strings.has_prefix(line, "#") do continue
		allow, allow_reason := find_marker(line, {"ALLOW"})
		remove, remove_reason := find_marker(line, {"REMOVE", "UNALLOW", "DENY"})
		if !allow && !remove do continue
		keys := core.find_keys(line)
		if len(keys) == 0 {
			append(&out.problems, fmt.aprintf("line %d: [%s] with no issue key — nothing to apply: %s", i + 1, "ALLOW" if allow else "REMOVE", line))
			continue
		}
		if allow && remove {
			append(&out.problems, fmt.aprintf("line %d: marked both [ALLOW] and [REMOVE] — skipped: %s", i + 1, line))
			continue
		}
		for k in keys {
			if allow do append(&out.allow, Decision{k, allow_reason})
			else do append(&out.remove, Decision{k, remove_reason})
		}
	}
	return out
}

@(private = "file")
ENGINE_HEADINGS :: [][2]string {
	{"check", "configured architectural rules"},
	{"enforce", "source-tag conformance — does the implementation obey its tags"},
	{"reference", "reference-architecture gate — structural deviation"},
	{"lock", "frozen implementations"},
}

@(private = "file")
REVIEW_HEADER :: []string {
	"# cdec review file",
	"#",
	"# One line per issue. To accept an issue as known-and-allowed, add [ALLOW]",
	"# anywhere on its line; add a reason with [ALLOW: why this is acceptable].",
	"# To withdraw an exception already granted, mark the line [REMOVE].",
	"# Lines starting with # are ignored, so commenting one out cancels it.",
	"#",
	"# Then apply the file:",
	"#     cdec exceptions patch --file <this file>",
	"#",
	"# Example:",
	"#     - [ALLOW: legacy, tracked in ARCH-42] [V-1A2B3C4D] [error] [no-new-classes] ...",
}

render_issue_line :: proc(i: Issue) -> string {
	prefix := "- [ACCEPTED] " if i.waived else "- "
	loc := fmt.aprintf(" [%s]", issue_location(i)) if i.file != "" else ""
	return fmt.aprintf("%s[%s] [%s] [%s]%s %s: %s", prefix, issue_key(i), i.severity, i.rule, loc, i.qualified_name, core.collapse_ws(i.message))
}

render_review :: proc(issues: []Issue, include_waived := false) -> string {
	items: [dynamic]Issue
	for i in issues do if include_waived || !i.waived do append(&items, i)
	lines: [dynamic]string
	for h in REVIEW_HEADER do append(&lines, h)
	if len(items) == 0 {
		append(&lines, "# No issues to review — the project is clean.")
		append(&lines, "")
		return strings.concatenate({strings.join(lines[:], "\n"), "\n"})
	}
	for pair in ENGINE_HEADINGS {
		group: [dynamic]Issue
		for i in items do if i.engine == pair[0] do append(&group, i)
		if len(group) == 0 do continue
		append(&lines, "")
		append(&lines, fmt.aprintf("## %s — %d issue(s)", pair[1], len(group)))
		any_locked := false
		for i in group do if !i.waivable do any_locked = true
		if any_locked do append(&lines, "## NOT EXCEPTABLE: a frozen implementation changes only via `cdec check --automatic-exceptions locks --force`.")
		append(&lines, "")
		slice.stable_sort_by(group[:], proc(a, b: Issue) -> bool {
			if a.rule != b.rule do return a.rule < b.rule
			if a.qualified_name != b.qualified_name do return a.qualified_name < b.qualified_name
			return a.detail < b.detail
		})
		for i in group do append(&lines, render_issue_line(i))
	}
	append(&lines, "")
	return strings.concatenate({strings.join(lines[:], "\n"), "\n"})
}

// ---------- applying decisions ----------

Apply_Result :: struct {
	allowed:        [dynamic]Issue,
	already_waived: [dynamic]Issue,
	removed:        [dynamic]Waiver,
	unknown:        [dynamic]string,
	refused:        [dynamic][2]string, // (key, explanation)
	not_waived:     [dynamic]string,
	malformed:      [dynamic]string,
	problems:       [dynamic]string,
}

apply_changed :: proc(r: Apply_Result) -> bool {return len(r.allowed) > 0 || len(r.removed) > 0}
apply_failed :: proc(r: Apply_Result) -> bool {return len(r.unknown) > 0 || len(r.refused) > 0 || len(r.malformed) > 0 || len(r.problems) > 0}

apply_decisions :: proc(store: ^Store, collected: ^Collected, d: Decisions, default_reason := "", actor := "") -> Apply_Result {
	result: Apply_Result
	for p in d.problems do append(&result.problems, p)
	who := actor if actor != "" else core.actor()
	for dec in d.allow {
		key := core.normalize_key(dec.key)
		if key == "" {
			append(&result.malformed, dec.key)
			continue
		}
		issue: Issue
		found := false
		// `{issue.key: issue}`: the last issue of a key.
		for i in collected.issues do if issue_key(i) == key {issue = i;found = true}
		if !found {
			append(&result.unknown, key)
			continue
		}
		if !issue.waivable {
			append(&result.refused, [2]string{key, not_waivable_message(issue)})
			continue
		}
		w := Waiver{engine = issue.engine, rule = issue.rule, qualified_name = issue.qualified_name, detail = issue.detail, reason = dec.reason if dec.reason != "" else default_reason, added = core.now_stamp(), added_by = who}
		if store_add(store, w) do append(&result.allowed, issue)
		else do append(&result.already_waived, issue)
	}
	for dec in d.remove do remove_one(store, dec.key, &result)
	return result
}

allow_keys :: proc(store: ^Store, collected: ^Collected, keys: []string, reason := "") -> Apply_Result {
	d: Decisions
	for k in keys do append(&d.allow, Decision{key = k})
	return apply_decisions(store, collected, d, reason)
}

remove_keys :: proc(store: ^Store, keys: []string) -> Apply_Result {
	result: Apply_Result
	for k in keys do remove_one(store, k, &result)
	return result
}

@(private = "file")
remove_one :: proc(store: ^Store, raw: string, result: ^Apply_Result) {
	key := core.normalize_key(raw)
	if key == "" {
		append(&result.malformed, raw)
		return
	}
	if !store_has(store, key) {
		append(&result.not_waived, key)
		return
	}
	w, real, _ := store_remove(store, key)
	if real do append(&result.removed, w)
	else do append(&result.removed, Waiver{engine = "check", rule = "(hand-written key)", qualified_name = key})
}

// Drop exceptions whose issue no longer occurs, for the engines that ran.
prune :: proc(store: ^Store, collected: ^Collected) -> [dynamic]Waiver {
	live: map[string]bool
	for i in collected.issues do live[issue_key(i)] = true
	stale: [dynamic]Waiver
	for w in store.waivers {
		if core.contains_str(collected.engines_ran[:], w.engine) && waiver_key(w) not_in live do append(&stale, w)
	}
	for w in stale do store_remove(store, waiver_key(w))
	return stale
}
