// The catalog of architectural-rule tags (`core/rules.py`), the review keys
// (`core/keys.py`), and the result types that the engines share.
package core

import "core:fmt"
import "core:strings"

Rule_Spec :: struct {
	id:              string,
	python_name:     string,
	csharp_name:     string,
	targets:         []string,
	params:          []string,
	enforcement:     string,
	summary:         string,
	julia_name:      string, // defaults to python_name
	annotation_name: string, // defaults to python_name
}

RULE_CATALOG := [?]Rule_Spec {
	{id = "no-instantiation", python_name = "no_instantiation", csharp_name = "NoInstantiation", targets = {"class", "operation"}, params = {"allow"}, enforcement = "implementation", summary = "May not construct objects (except types listed in `allow`)."},
	{id = "no-side-effects", python_name = "no_side_effects", csharp_name = "NoSideEffects", targets = {"operation"}, params = {"allow"}, enforcement = "drift", summary = "Must be free of side effects (body analysis deferred; tag is captured + frozen)."},
	{id = "sealed", python_name = "sealed", csharp_name = "Sealed", targets = {"class"}, enforcement = "implementation", summary = "May not be subclassed (composition over inheritance)."},
	{id = "immutable", python_name = "immutable", csharp_name = "Immutable", targets = {"class"}, enforcement = "implementation", summary = "Fields may not be reassigned after construction."},
	{id = "factory", python_name = "factory", csharp_name = "Factory", targets = {"class", "operation"}, params = {"creates"}, enforcement = "implementation", summary = "Designated constructor of the types in `creates`; instantiation elsewhere is forbidden."},
	{id = "locked", python_name = "locked", csharp_name = "Locked", targets = {"class", "operation"}, params = {"reason", "owner"}, enforcement = "lock", summary = "Implementation is frozen: any semantic change to the body fails `cdec lock check` until a lead re-baselines it."},
	{id = "layer", python_name = "layer", csharp_name = "Layer", targets = {"class"}, params = {"name"}, enforcement = "architectural", summary = "Assigns the class to an architectural layer for dependency-direction checks."},
}

LOCK_RULE :: "locked"

PYTHON_SHIM_MODULES := [?]string{"cdec_rules", "code_constraints.rules"}
CSHARP_SHIM_NAMESPACE :: "CodeConstraints.Rules"
JULIA_SHIM_MODULES :: [?]string{"CdecRules"}
ANNOTATION_MARKER :: "@cdec"
SHIM_FILENAMES :: [?]string{"cdec_rules.lua", "cdec_rules.odin", "CdecRules.jl"}

spec_by_id :: proc(id: string) -> ^Rule_Spec {
	for &s in RULE_CATALOG do if s.id == id do return &s
	return nil
}

spec_by_python_name :: proc(name: string) -> ^Rule_Spec {
	for &s in RULE_CATALOG do if s.python_name == name do return &s
	return nil
}

// Tolerates the optional `Attribute` suffix.
spec_by_csharp_name :: proc(name: string) -> ^Rule_Spec {
	for &s in RULE_CATALOG do if s.csharp_name == name do return &s
	if strings.has_suffix(name, "Attribute") do return spec_by_csharp_name(name[:len(name) - len("Attribute")])
	return nil
}

// With or without the leading `@`.
spec_by_julia_name :: proc(name: string) -> ^Rule_Spec {
	n := strings.trim_left(name, "@")
	for &s in RULE_CATALOG {
		jn := s.julia_name if s.julia_name != "" else s.python_name
		if jn == n do return &s
	}
	return nil
}

spec_by_annotation_name :: proc(name: string) -> ^Rule_Spec {
	for &s in RULE_CATALOG {
		an := s.annotation_name if s.annotation_name != "" else s.python_name
		if an == name do return &s
	}
	return nil
}

// ---------- review keys ----------

// Engine name -> key prefix letter (`core/keys.py`).
key_prefix :: proc(engine: string) -> (prefix: string, ok: bool) {
	switch engine {
	case "check":
		return "V", true
	case "enforce":
		return "F", true
	case "lock":
		return "L", true
	case "reference":
		return "R", true
	}
	return "", false
}

prefix_engine :: proc(prefix: byte) -> string {
	switch prefix {
	case 'V':
		return "check"
	case 'F':
		return "enforce"
	case 'L':
		return "lock"
	case 'R':
		return "reference"
	}
	return ""
}

KEY_HEX_LEN :: 8

// `make_key`: `<prefix>-<sha256(engine|rule|qname|detail)[:8] upper>`.
make_key :: proc(engine, rule, qualified_name: string, detail := "") -> string {
	prefix, ok := key_prefix(engine)
	if !ok do fmt.panicf("unknown engine: %q", engine)
	raw := strings.join({engine, rule, qualified_name, detail}, "|", context.temp_allocator)
	h := sha256_hex(raw, context.temp_allocator)
	return fmt.aprintf("%s-%s", prefix, strings.to_upper(h[:KEY_HEX_LEN], context.temp_allocator))
}

@(private = "file")
is_upper_hex :: proc(c: byte) -> bool {return (c >= '0' && c <= '9') || (c >= 'A' && c <= 'F')}

@(private = "file")
is_word :: proc(c: byte) -> bool {
	return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_'
}

is_key :: proc(text: string) -> bool {
	t := strings.trim_space(text)
	if len(t) != 2 + KEY_HEX_LEN || t[1] != '-' || prefix_engine(t[0]) == "" do return false
	for c in transmute([]byte)t[2:] do if !is_upper_hex(c) do return false
	return true
}

// Every key in `text`, in order, de-duplicated (`\b[VFLR]-[0-9A-F]{8}\b`).
find_keys :: proc(text: string) -> [dynamic]string {
	out: [dynamic]string
	n := len(text)
	for i := 0; i + 2 + KEY_HEX_LEN <= n; i += 1 {
		if prefix_engine(text[i]) == "" || text[i + 1] != '-' do continue
		if i > 0 && is_word(text[i - 1]) do continue
		end := i + 2 + KEY_HEX_LEN
		ok := true
		for c in transmute([]byte)text[i + 2:end] do if !is_upper_hex(c) {ok = false;break}
		if !ok || (end < n && is_word(text[end])) do continue
		key := text[i:end]
		if !contains_str(out[:], key) do append(&out, key)
	}
	return out
}

// Accept a key the way a person retypes it. Returns "" if it isn't a key.
normalize_key :: proc(text: string) -> string {
	c, _ := strings.remove_all(strings.to_upper(strings.trim_space(text)), " ")
	if c != "" && !strings.contains_rune(c, '-') && len(c) == KEY_HEX_LEN + 1 {
		c = fmt.aprintf("%c-%s", c[0], c[1:])
	}
	return c if is_key(c) else ""
}

// ---------- shared result types ----------

// A conformance violation found by a body analyzer (Engine B, `enforce/model.py`).
// Defined here, not in the engine, so the language packages can produce it
// without importing the engine that imports them.
Finding :: struct {
	rule:           string,
	qualified_name: string,
	message:        string,
	file:           string,
	line:           int,
	detail:         string,
}

// A lockable element with its digest (Engine C, `lock/model.py`).
Lock_Target :: struct {
	target:   string,
	kind:     string, // class | method | function
	digest:   string,
	algo:     string,
	file:     string,
	line:     int,
	declared: bool,
	params:   Str_Map,
}

// A tag parameter by case-insensitive name, with one layer of quotes removed.
lock_target_param :: proc(t: Lock_Target, name: string) -> string {
	for k, i in t.params.keys {
		if strings.to_lower(k, context.temp_allocator) == name do return unquote_once(t.params.values[i])
	}
	return ""
}

// The kwargs of the `@locked` tags in `rules`, merged the way the Python
// fingerprinters do: the first tag wins on a key that two tags set.
merge_lock_params :: proc(params: ^Str_Map, declared: ^bool, rules: []Rule_Annotation) {
	for r in rules {
		if r.name != LOCK_RULE do continue
		declared^ = true
		for k, i in r.kwargs.keys {
			if _, ok := str_map_get(params^, k); !ok do str_map_set(params, k, r.kwargs.values[i])
		}
	}
}
