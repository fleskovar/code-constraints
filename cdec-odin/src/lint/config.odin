// `.cdec/rules.yaml`: the settings and the rules (`lint/config.py`).
// The rules live in the `rules:` list of rules.yaml or in `.cdec/rules/*.yaml`,
// never in both.
package lint

import "core:fmt"
import "core:os"
import "core:slice"
import "core:strings"
import "cdec:core"

CONFIG_FILENAME :: "config.yaml" // legacy
REFERENCE_FILENAME :: "reference.xmi"
RULES_DIRNAME :: "rules"
SCOPE_STEPS :: []string{"diagrams", "snapshots", "proposals", "check"}

Project_Config :: struct {
	language:   string,
	source:     string,
	config_dir: string,
	reference:  string, // "" = .cdec/reference.xmi
	json_out:   string,
	log_out:    string,
	scopes:     core.Str_Map,
}

source_for :: proc(cfg: Project_Config, step: string) -> string {
	if v, ok := core.str_map_get(cfg.scopes, step); ok do return v
	return cfg.source
}

reference_path :: proc(cfg: Project_Config) -> string {
	return cfg.reference if cfg.reference != "" else core.join_path(cfg.config_dir, REFERENCE_FILENAME)
}

rules_path :: proc(config_dir: string) -> string {return core.join_path(config_dir, core.RULES_FILENAME)}

// The `.cdec/` folder of `root` or of a folder above it, up to the git root.
find_config_dir :: proc(root: string) -> string {
	start := core.absolute_path(root)
	cur := start
	for {
		candidate := core.join_path(cur, ".cdec")
		if core.is_dir(candidate) do return candidate
		if os.exists(core.join_path(cur, ".git")) do break
		parent := core.parent_dir(cur)
		if parent == cur || parent == "" do break
		cur = parent
	}
	return core.join_path(start, ".cdec")
}

// The folder that the paths of a config are relative to: the one that holds
// `.cdec/`. With several codebases, the config is in `.cdec/<name>/` and the
// master file `.cdec/project.yaml` is next to it (`core/codebases.py`).
project_root :: proc(config_dir: string) -> string {
	where_ := core.absolute_path(config_dir)
	parent := core.parent_dir(where_)
	master := core.join_path(parent, "project.yaml")
	if !core.is_file(master) do return parent
	// Another tool can have a `project.yaml` next to `.cdec/`.
	doc, err := core.load_document(master)
	if err != "" do return parent
	names, _ := core.map_get(doc, "codebases")
	if list, ok := names.(core.List); ok {
		for name in list do if core.value_str(name) == core.last_segment(core.to_slash(where_), '/') do return core.parent_dir(parent)
	}
	return parent
}

@(private = "file")
is_list :: proc(v: core.Value) -> bool {
	_, ok := v.(core.List)
	return ok
}

// A path in the config, relative to the project root.
@(private = "file")
resolve_path :: proc(value: string, base: string) -> string {
	if os.is_absolute_path(value) do return value
	return core.absolute_path(core.join_path(base, value))
}

legacy_files :: proc(config_dir: string) -> [dynamic]string {
	out: [dynamic]string
	for name in ([]string{CONFIG_FILENAME, "baseline.yaml", "locks.yaml"}) {
		p := core.join_path(config_dir, name)
		if core.is_file(p) do append(&out, p)
	}
	return out
}

load_project_config :: proc(config_dir: string) -> (cfg: Project_Config, err: string) {
	rules_file := rules_path(config_dir)
	legacy := core.join_path(config_dir, CONFIG_FILENAME)
	if !core.is_file(rules_file) && !core.is_file(legacy) {
		return {}, fmt.aprintf("missing %s. Run `cdec init` to scaffold it.", rules_file)
	}
	raw, derr := core.load_document(rules_file)
	if derr != "" do return {}, derr
	merged := core.new_map()
	if core.is_file(legacy) {
		old, lerr := core.load_document(legacy)
		if lerr != "" do return {}, lerr
		for k, i in old.keys do if k != "lock" do core.map_set(merged, k, old.values[i])
	}
	for k, i in raw.keys do core.map_set(merged, k, raw.values[i])
	where_ := rules_file if core.is_file(rules_file) else legacy
	base := project_root(config_dir)

	lang := core.get_str_keep(merged, "language")
	if !core.is_supported_language(lang) {
		return {}, fmt.aprintf("%s: 'language' must be one of: %s", where_, strings.join(core.SUPPORTED_LANGUAGES[:], ", "))
	}
	if sv, _ := core.map_get(merged, "source"); is_list(sv) {
		return {}, fmt.aprintf("%s: 'source' lists several folders. The Python `cdec` reads them; this binary reads one.", where_)
	}
	source := core.get_str(merged, "source")
	if source == "" do return {}, fmt.aprintf("%s: 'source' is required", where_)

	reference := core.get_str(merged, "reference")
	if reference == "" {
		bv, _ := core.map_get(merged, "baseline")
		if bm := core.as_map(bv); bm != nil do reference = core.get_str(bm, "reference")
	}

	output := core.new_map()
	if ov, ok := core.map_get(merged, "output"); ok && core.truthy(ov) {
		output = core.as_map(ov)
		if output == nil do return {}, fmt.aprintf("%s: 'output' must be a mapping", where_)
	}
	cfg = Project_Config{language = lang, source = resolve_path(source, base), config_dir = config_dir}
	if reference != "" do cfg.reference = resolve_path(reference, base)
	if j := core.get_str(output, "json"); j != "" do cfg.json_out = resolve_path(j, base)
	if l := core.get_str(output, "log"); l != "" do cfg.log_out = resolve_path(l, base)

	if sv, ok := core.map_get(merged, "scopes"); ok && core.truthy(sv) {
		scopes := core.as_map(sv)
		if scopes == nil do return {}, fmt.aprintf("%s: 'scopes' must be a mapping of step to folder", where_)
		unknown: [dynamic]string
		for step in scopes.keys do if !core.contains_str(SCOPE_STEPS, step) do append(&unknown, step)
		if len(unknown) > 0 {
			slice.sort(unknown[:])
			return {}, fmt.aprintf("%s: unknown step in 'scopes': %s. The steps are: %s", where_, strings.join(unknown[:], ", "), strings.join(SCOPE_STEPS, ", "))
		}
		for step, i in scopes.keys {
			if is_list(scopes.values[i]) do return {}, fmt.aprintf("%s: 'scopes: %s' lists several folders. The Python `cdec` reads them; this binary reads one.", where_, step)
		}
		for step, i in scopes.keys do core.str_map_set(&cfg.scopes, step, resolve_path(core.value_str(scopes.values[i]), base))
	}
	return cfg, ""
}

// The documents that hold the rules: the `rules/*.yaml` files when there are
// any, else rules.yaml. Both declaring rules is an error.
available_rule_files :: proc(config_dir: string) -> (files: [dynamic]string, err: string) {
	folder := core.join_path(config_dir, RULES_DIRNAME)
	folder_files: [dynamic]string
	if core.is_dir(folder) {
		entries, _ := os.read_all_directory_by_path(folder, context.allocator)
		for e in entries {
			if e.type != .Regular do continue
			if s := core.path_suffix(e.name); s == ".yaml" || s == ".yml" do append(&folder_files, e.fullpath)
		}
		slice.sort_by(folder_files[:], proc(a, b: string) -> bool {return core.path_less(core.to_slash(a), core.to_slash(b))})
	}
	root := rules_path(config_dir)
	if len(folder_files) == 0 {
		if core.is_file(root) do append(&files, root)
		return files, ""
	}
	doc, derr := core.load_document(root)
	if derr != "" do return {}, derr
	if rv, ok := core.map_get(doc, "rules"); ok && core.truthy(rv) {
		names: [dynamic]string
		for f in folder_files do append(&names, core.last_segment(core.to_slash(f), '/'))
		return {}, fmt.aprintf("%s: rules are declared in two places. Remove the 'rules:' list from %s (move it into %s/), or delete %s/ (%s). Settings, exceptions and locks stay in %s either way.", config_dir, core.RULES_FILENAME, RULES_DIRNAME, RULES_DIRNAME, strings.join(names[:], ", "), core.RULES_FILENAME)
	}
	return folder_files, ""
}

rule_files :: proc(config_dir: string, only: []string) -> (files: [dynamic]string, err: string) {
	available, aerr := available_rule_files(config_dir)
	if aerr != "" do return {}, aerr
	if len(only) == 0 do return available, ""
	for name in only {
		wanted := core.last_segment(core.to_slash(name), '/')
		found := false
		for p in available {
			base := core.last_segment(core.to_slash(p), '/')
			if wanted == base || wanted == core.path_stem(base) {
				append(&files, p)
				found = true
				break
			}
		}
		if !found {
			names: [dynamic]string
			for p in available do append(&names, core.last_segment(core.to_slash(p), '/'))
			listed := strings.join(names[:], ", ") if len(names) > 0 else "none"
			return {}, fmt.aprintf("no rule file named %s in %s. Available: %s", core.py_repr(name), config_dir, listed)
		}
	}
	return files, ""
}

load_rules :: proc(config_dir: string, only: []string = nil) -> (rules: [dynamic]Rule, err: string) {
	files, ferr := rule_files(config_dir, only)
	if ferr != "" do return {}, ferr
	if len(files) == 0 do return {}, fmt.aprintf("missing %s. Run `cdec init` to scaffold it.", rules_path(config_dir))
	seen: [dynamic]string
	root := rules_path(config_dir)
	for path in files {
		doc, derr := core.load_document(path)
		if derr != "" do return {}, derr
		if path != root {
			if !core.map_has(doc, "rules") do return {}, fmt.aprintf("%s: not a rule file. It needs a top-level 'rules:' list.", path)
			extra: [dynamic]string
			for k in doc.keys do if k != "rules" do append(&extra, k)
			if len(extra) > 0 {
				slice.sort(extra[:])
				return {}, fmt.aprintf("%s: only 'rules:' is allowed in %s/; found %s. Settings, exceptions and locks stay in %s.", path, RULES_DIRNAME, strings.join(extra[:], ", "), core.RULES_FILENAME)
			}
		}
		rv, _ := core.map_get(doc, "rules")
		if core.is_null(rv) || !core.truthy(rv) do continue
		entries, is_list := rv.(core.List)
		if !is_list do return {}, fmt.aprintf("%s: 'rules' must be a list", path)
		for entry, i in entries {
			r, ok, berr := build_rule(path, i, entry, &seen)
			if berr != "" do return {}, berr
			if ok do append(&rules, r)
		}
	}
	return rules, ""
}

// One rule from a `rules:` entry. `ok` is false for `severity: off`.
build_rule :: proc(path: string, i: int, entry: core.Value, seen: ^[dynamic]string) -> (rule: Rule, ok: bool, err: string) {
	m := core.as_map(entry)
	if m == nil do return {}, false, fmt.aprintf("%s: rules[%d] must be a mapping", path, i)
	rule_id := core.get_str(m, "id")
	type_name := core.get_str(m, "type")
	if rule_id == "" do return {}, false, fmt.aprintf("%s: rules[%d] missing 'id'", path, i)
	if core.contains_str(seen[:], rule_id) do return {}, false, fmt.aprintf("%s: duplicate rule id %s", path, core.py_repr(rule_id))
	append(seen, rule_id)
	if type_name == "" do return {}, false, fmt.aprintf("%s: rules[%d] (id=%s) missing 'type'", path, i, rule_id)
	spec, known := rule_type(type_name)
	if !known {
		return {}, false, fmt.aprintf("%s: rules[%d] (id=%s) has unknown type %s. Known types: %s", path, i, rule_id, core.py_repr(type_name), strings.join(known_rule_types()[:], ", "))
	}
	sev_raw := "error"
	if sv, has := core.map_get(m, "severity"); has {
		if b, is_bool := sv.(bool); is_bool do sev_raw = "on" if b else "off"
		else do sev_raw = core.value_str(sv)
	}
	severity: Severity
	switch sev_raw {
	case "error":
		severity = .Error
	case "warning":
		severity = .Warning
	case "off", "none":
		return {}, false, ""
	case:
		return {}, false, fmt.aprintf("%s: rules[%d] (id=%s) has invalid severity %s", path, i, rule_id, core.py_repr(sev_raw))
	}
	scope := spec.default_scope
	if sv, has := core.map_get(m, "scope"); has do scope = core.value_str(sv)
	if scope != "diff" && scope != "snapshot" do return {}, false, fmt.aprintf("%s: rules[%d] (id=%s) has invalid scope %s", path, i, rule_id, core.py_repr(scope))
	ignore: [dynamic]string
	if iv, has := core.map_get(m, "ignore"); has && core.truthy(iv) {
		list, is_list := iv.(core.List)
		if !is_list do return {}, false, fmt.aprintf("%s: rules[%d] (id=%s) 'ignore' must be a list", path, i, rule_id)
		for x in list do append(&ignore, core.value_str(x))
	}
	options := core.new_map()
	for k, j in m.keys {
		switch k {
		case "id", "type", "severity", "scope", "message", "ignore":
		case:
			core.map_set(options, k, m.values[j])
		}
	}
	rule = Rule{rule_id = rule_id, type_name = type_name, severity = severity, scope = scope, message = core.get_str(m, "message"), ignore = ignore, options = options}
	if verr := validate_options(rule); verr != "" do return {}, false, fmt.aprintf("%s: rules[%d] (id=%s): %s", path, i, rule_id, verr)
	return rule, true, ""
}
