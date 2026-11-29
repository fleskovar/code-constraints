// The implementation-freeze engine (Engine C): `lock/model.py`, `lock/store.py`
// and `lock/engine.py`. A lock is an AST digest; the ledger is the `locks:`
// section of `.cdec/rules.yaml`.
package lock

import "core:fmt"
import "core:slice"
import "core:strings"
import "cdec:core"
import "cdec:langs"

LOCKFILE_VERSION :: 1
BYPASS_ENV :: "CDEC_LOCK_BYPASS"
BYPASS_REASON_ENV :: "CDEC_LOCK_BYPASS_REASON"

Entry :: struct {
	target:      string,
	kind:        string,
	digest:      string,
	algo:        string,
	file:        string,
	locked_at:   string,
	locked_by:   string,
	reason:      string,
	via_pattern: bool,
}

Violation :: struct {
	kind:     string, // changed | missing | removed | unlocked | algo-mismatch
	target:   string,
	message:  string,
	file:     string,
	line:     int,
	expected: string,
	actual:   string,
	reason:   string,
	owner:    string,
}

Report :: struct {
	violations:    [dynamic]Violation,
	checked:       int,
	declared:      int,
	bypassed:      bool,
	bypass_reason: string,
}

Options :: struct {
	include_docstrings: bool,
	patterns:           []string,
}

Update_Result :: struct {
	added, updated, removed: [dynamic]Entry,
	unchanged:               int,
	blocked:                 [dynamic]Violation,
	stale:                   [dynamic]Entry,
}

update_changed :: proc(r: Update_Result) -> bool {
	return len(r.added) > 0 || len(r.updated) > 0 || len(r.removed) > 0
}

// An ordered target -> entry ledger.
Ledger :: struct {
	keys:    [dynamic]string,
	entries: map[string]Entry,
}

ledger_put :: proc(l: ^Ledger, e: Entry) {
	if e.target not_in l.entries do append(&l.keys, e.target)
	l.entries[e.target] = e
}

ledger_delete :: proc(l: ^Ledger, target: string) {
	delete_key(&l.entries, target)
	for k, i in l.keys {
		if k == target {
			ordered_remove(&l.keys, i)
			return
		}
	}
}

// (rules.yaml, legacy locks.yaml). A YAML file passed directly has no legacy file.
ledger_paths :: proc(config_dir: string) -> (string, string) {
	s := core.path_suffix(config_dir)
	if s == ".yaml" || s == ".yml" do return config_dir, ""
	return core.join_path(config_dir, core.RULES_FILENAME), core.join_path(config_dir, "locks.yaml")
}

load_locks :: proc(config_dir: string) -> (ledger: Ledger, err: string) {
	rules_file, legacy := ledger_paths(config_dir)
	items: core.List
	path := rules_file
	for candidate in ([]string{rules_file, legacy}) {
		if candidate == "" || !core.is_file(candidate) do continue
		doc, derr := core.load_document(candidate)
		if derr != "" do return {}, derr
		if v, has := core.map_get(doc, "version"); has {
			n, is_int := v.(i64)
			if !is_int || n > LOCKFILE_VERSION {
				return {}, fmt.aprintf("%s: lockfile version %s is newer than this code-constraints supports (max %d); upgrade with `cdec update`.", candidate, core.value_str(v), LOCKFILE_VERSION)
			}
		}
		found, _ := core.map_get(doc, "locks")
		if core.is_null(found) || !core.truthy(found) do continue
		list, is_list := found.(core.List)
		if !is_list do return {}, fmt.aprintf("%s: 'locks' must be a list", candidate)
		items, path = list, candidate
		break
	}
	for item, i in items {
		m := core.as_map(item)
		if m == nil do return {}, fmt.aprintf("%s: locks[%d] must be a mapping", path, i)
		target := core.get_str(m, "target")
		digest := core.get_str(m, "digest")
		if target == "" || digest == "" do return {}, fmt.aprintf("%s: locks[%d] needs both 'target' and 'digest'", path, i)
		ledger_put(&ledger, Entry{target = target, kind = core.get_str(m, "kind", "class"), digest = digest, algo = core.get_str(m, "algo"), file = core.get_str(m, "file"), locked_at = core.get_str(m, "locked_at"), locked_by = core.get_str(m, "locked_by"), reason = core.get_str(m, "reason"), via_pattern = core.get_bool(m, "via_pattern")})
	}
	return ledger, ""
}

// Write the `locks:` section, sorted by target. Returns the file written.
write_locks :: proc(config_dir: string, ledger: ^Ledger) -> (path: string, err: string) {
	rules_file, _ := ledger_paths(config_dir)
	keys := core.sorted_strings(ledger.keys[:])
	list: core.List
	for k in keys {
		e := ledger.entries[k]
		m := core.new_map()
		core.map_set(m, "target", e.target)
		core.map_set(m, "kind", e.kind)
		core.map_set(m, "algo", e.algo)
		core.map_set(m, "digest", e.digest)
		if e.file != "" do core.map_set(m, "file", e.file)
		if e.locked_at != "" do core.map_set(m, "locked_at", e.locked_at)
		if e.locked_by != "" do core.map_set(m, "locked_by", e.locked_by)
		if e.reason != "" do core.map_set(m, "reason", e.reason)
		if e.via_pattern do core.map_set(m, "via_pattern", true)
		append(&list, m)
	}
	err = core.write_sections(rules_file, {"locks"}, {list})
	return rules_file, err
}

collect_targets :: proc(root, lang: string, opts: Options) -> (targets: [dynamic]core.Lock_Target, err: string) {
	t, ok := langs.collect_lockables(root, lang, opts.include_docstrings)
	if !ok {
		return {}, fmt.aprintf("implementation locks support python, csharp, odin, lua and julia; got %s. Implementation freezing needs an AST fingerprinter for the language.", core.py_repr(lang))
	}
	return t, ""
}

is_locked_target :: proc(t: core.Lock_Target, patterns: []string) -> bool {
	return t.declared || core.match_any_glob(t.target, patterns)
}

@(private = "file")
env_bypass :: proc() -> (bool, string) {
	raw := strings.to_lower(core.get_env(BYPASS_ENV))
	enabled := raw == "1" || raw == "true" || raw == "yes" || raw == "on"
	return enabled, core.get_env(BYPASS_REASON_ENV) if enabled else ""
}

check_locks :: proc(root, lang: string, ledger: ^Ledger, opts: Options, bypass := false, bypass_reason := "") -> (report: Report, err: string) {
	env_on, env_reason := env_bypass()
	report.bypassed = bypass || env_on
	report.bypass_reason = bypass_reason if bypass_reason != "" else env_reason
	targets, terr := collect_targets(root, lang, opts)
	if terr != "" do return report, terr
	by_name: map[string]core.Lock_Target
	for t in targets do by_name[t.target] = t
	for name in core.sorted_strings(ledger.keys[:]) {
		entry := ledger.entries[name]
		target, present := by_name[name]
		if !present {
			msg := fmt.aprintf("'%s' is locked in the ledger but no longer exists in the source. Deleting or renaming a frozen element is a change: restore it, or have a lead drop the lock with `cdec check --automatic-exceptions locks --force`.", name)
			if entry.reason != "" do msg = fmt.aprintf("%s\nLock reason: %s", msg, entry.reason)
			append(&report.violations, Violation{kind = "removed", target = name, file = entry.file, message = msg, reason = entry.reason, owner = entry.locked_by})
			continue
		}
		if entry.algo != "" && target.algo != entry.algo {
			append(&report.violations, Violation{kind = "algo-mismatch", target = name, file = target.file, line = target.line, expected = entry.algo, actual = target.algo, message = fmt.aprintf("'%s' was baselined with digest algorithm '%s' but this code-constraints computes '%s'. The digests are not comparable — re-baseline with `cdec check --automatic-exceptions locks --force` after confirming the implementation is unchanged.", name, entry.algo, target.algo)})
			continue
		}
		if target.digest != entry.digest {
			append(&report.violations, Violation{kind = "changed", target = name, file = target.file, line = target.line, expected = entry.digest, actual = target.digest, message = changed_message(name, entry, target), reason = entry.reason if entry.reason != "" else core.lock_target_param(target, "reason"), owner = entry.locked_by if entry.locked_by != "" else core.lock_target_param(target, "owner")})
			continue
		}
		if !entry.via_pattern && !is_locked_target(target, opts.patterns) {
			append(&report.violations, Violation{kind = "unlocked", target = name, file = target.file, line = target.line, message = fmt.aprintf("'%s' is recorded in the lock ledger but its @%s tag is gone. Removing the tag does not remove the lock — restore it, or have a lead run `cdec check --automatic-exceptions locks --force`.", name, core.LOCK_RULE), reason = entry.reason, owner = entry.locked_by})
		}
	}
	report.checked = len(ledger.keys)
	for t in targets {
		if !is_locked_target(t, opts.patterns) do continue
		report.declared += 1
		if t.target in ledger.entries do continue
		append(&report.violations, Violation{kind = "missing", target = t.target, file = t.file, line = t.line, actual = t.digest, message = fmt.aprintf("'%s' is tagged @%s but has no baseline digest, so nothing is being verified. Record it with `cdec check --automatic-exceptions locks`.", t.target, core.LOCK_RULE), reason = core.lock_target_param(t, "reason"), owner = core.lock_target_param(t, "owner")})
	}
	return report, ""
}

@(private = "file")
changed_message :: proc(name: string, entry: Entry, target: core.Lock_Target) -> string {
	lines: [dynamic]string
	append(&lines, fmt.aprintf("'%s' is a frozen %s and its implementation changed.", name, entry.kind if entry.kind != "" else target.kind))
	if entry.reason != "" do append(&lines, fmt.aprintf("Lock reason: %s", entry.reason))
	if entry.locked_by != "" {
		on := fmt.aprintf(" on %s", entry.locked_at) if entry.locked_at != "" else ""
		append(&lines, fmt.aprintf("Locked by: %s%s", entry.locked_by, on))
	}
	append(&lines, "Revert the change, or ask a lead to approve a re-baseline with `cdec check --automatic-exceptions locks --force`.")
	return strings.join(lines[:], "\n")
}

default_owner :: proc() -> string {
	for k in ([]string{"CDEC_LOCK_OWNER", "GIT_AUTHOR_NAME", "USERNAME", "USER"}) do if v := core.get_env(k); v != "" do return v
	return ""
}

// Re-record digests. Adding a lock is free; re-baselining a drifted digest,
// or dropping a released entry, needs `force`.
update_locks :: proc(root, lang: string, ledger: Ledger, opts: Options, only: []string = nil, force := false, prune := true) -> (out: Ledger, result: Update_Result, err: string) {
	targets, terr := collect_targets(root, lang, opts)
	if terr != "" do return out, result, terr
	by_name: map[string]core.Lock_Target
	for t in targets do by_name[t.target] = t
	for k in ledger.keys do ledger_put(&out, ledger.entries[k])
	stamp := core.now_stamp()
	who := default_owner()
	for t in targets {
		if !is_locked_target(t, opts.patterns) do continue
		if len(only) > 0 && !core.match_any_glob(t.target, only) do continue
		existing, has := out.entries[t.target]
		via := !t.declared
		if !has {
			e := entry_for(t, stamp, who, "", via)
			ledger_put(&out, e)
			append(&result.added, e)
		} else if existing.digest == t.digest && existing.algo == t.algo {
			result.unchanged += 1
		} else if force {
			e := entry_for(t, stamp, who, existing.reason, via)
			ledger_put(&out, e)
			append(&result.updated, e)
		} else {
			append(&result.blocked, Violation{kind = "changed", target = t.target, file = t.file, line = t.line, expected = existing.digest, actual = t.digest, message = fmt.aprintf("'%s' has drifted from its baseline. Re-baselining a frozen implementation requires --force (and a lead's approval on the `locks:` diff in .cdec/rules.yaml).", t.target), reason = existing.reason, owner = existing.locked_by})
		}
	}
	keys := slice.clone(out.keys[:])
	for name in keys {
		if len(only) > 0 && !core.match_any_glob(name, only) do continue
		if cur, ok := by_name[name]; ok && is_locked_target(cur, opts.patterns) do continue
		entry := out.entries[name]
		if prune && force {
			ledger_delete(&out, name)
			append(&result.removed, entry)
		} else {
			append(&result.stale, entry)
		}
	}
	return out, result, ""
}

@(private = "file")
entry_for :: proc(t: core.Lock_Target, stamp, who, reason: string, via_pattern: bool) -> Entry {
	r := reason if reason != "" else core.lock_target_param(t, "reason")
	return Entry{target = t.target, kind = t.kind, digest = t.digest, algo = t.algo, file = t.file, locked_at = stamp, locked_by = who, reason = r, via_pattern = via_pattern}
}
