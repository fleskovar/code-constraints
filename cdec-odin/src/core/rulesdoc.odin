// `.cdec/rules.yaml`, the one file a project commits (`core/rulesdoc.py`).
//
// Writes are surgical: the tool-written sections (`exceptions:`, `locks:`)
// live below a marker at the end of the file, and a write keeps every byte
// above the marker. Reads parse the whole document.
package core

import "core:fmt"
import "core:strings"

RULES_FILENAME :: "rules.yaml"
MANAGED_KEYS :: [?]string{"exceptions", "locks"}

MANAGED_MARKER :: "# >>> cdec: managed section — rewritten by `cdec check --automatic-exceptions`\n" + "# >>> and by `cdec exceptions ...`. Edit the rules above this line, not below it.\n"

// Read the whole file as a mapping. A missing file is an empty document.
load_document :: proc(path: string) -> (doc: ^Map, err: string) {
	if !is_file(path) do return new_map(), ""
	text, ok := read_text(path)
	if !ok do return nil, fmt.aprintf("%s: cannot read the file", path)
	v, yerr := yaml_parse(text)
	if yerr != "" do return nil, fmt.aprintf("%s: not valid YAML (%s)", path, yerr)
	if is_null(v) do return new_map(), ""
	m := as_map(v)
	if m == nil do return nil, fmt.aprintf("%s: top-level must be a mapping", path)
	return m, ""
}

@(private = "file")
is_managed :: proc(key: string) -> bool {
	for k in MANAGED_KEYS do if k == key do return true
	return false
}

// Replace the named tool-owned sections and keep everything else. An empty
// value removes its section.
write_sections :: proc(path: string, keys: []string, values: []Value) -> (err: string) {
	for k in keys {
		if !is_managed(k) do return fmt.aprintf("refusing to write non-managed section(s) ['%s'] into %s", k, path)
	}
	text := ""
	if is_file(path) {
		t, ok := read_text(path)
		if !ok do return fmt.aprintf("%s: cannot read the file", path)
		text = t
	}
	prefix, existing := split_managed(text)
	merged := existing
	for k, i in keys {
		if truthy(values[i]) do map_set(merged, k, values[i])
		else do map_delete(merged, k)
	}
	body := strings.builder_make()
	for k in MANAGED_KEYS {
		if v, ok := map_get(merged, k); ok do strings.write_string(&body, yaml_dump_section(k, v))
	}
	out := prefix
	if out != "" && !strings.has_suffix(out, "\n") do out = strings.concatenate({out, "\n"})
	if strings.builder_len(body) > 0 {
		if out != "" && !strings.has_suffix(out, "\n\n") do out = strings.concatenate({out, "\n"})
		out = strings.concatenate({out, MANAGED_MARKER, strings.to_string(body)})
	}
	if !write_text(path, out) do return fmt.aprintf("cannot write %s", path)
	return ""
}

// (verbatim prefix, parsed managed sections). A hand-placed managed key
// higher up the file is lifted out too, so a write never duplicates a key.
@(private = "file")
split_managed :: proc(text: string) -> (prefix: string, managed: ^Map) {
	lines := split_keepends(text)
	spans := top_level_spans(lines[:])
	drop := make([]bool, len(lines))
	mt := strings.builder_make()
	for s in spans {
		if !is_managed(s.key) do continue
		for i in s.start ..< s.end {
			drop[i] = true
			strings.write_string(&mt, lines[i])
		}
	}
	pb := strings.builder_make()
	for line, i in lines do if !drop[i] do strings.write_string(&pb, line)
	p := strings.to_string(pb)
	p, _ = strings.replace_all(p, MANAGED_MARKER, "")
	for marker_line in split_keepends(MANAGED_MARKER) do p, _ = strings.replace_all(p, marker_line, "")
	p = strings.trim_right(p, "\n")
	if p != "" do p = strings.concatenate({p, "\n"})
	managed_text := strings.to_string(mt)
	if strings.trim_space(managed_text) == "" do return p, new_map()
	v, err := yaml_parse(managed_text)
	if err != "" do return p, new_map()
	m := as_map(v)
	if m == nil do return p, new_map()
	return p, m
}

// `str.splitlines(keepends=True)` for `\n` text.
split_keepends :: proc(text: string) -> [dynamic]string {
	out: [dynamic]string
	start := 0
	for i in 0 ..< len(text) {
		if text[i] == '\n' {
			append(&out, text[start:i + 1])
			start = i + 1
		}
	}
	if start < len(text) do append(&out, text[start:])
	return out
}

@(private = "file")
Span :: struct {
	key:        string,
	start, end: int,
}

// `^([A-Za-z_][A-Za-z0-9_-]*)\s*:`
@(private = "file")
top_key :: proc(line: string) -> (string, bool) {
	if line == "" do return "", false
	c := line[0]
	if !((c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_') do return "", false
	i := 1
	for i < len(line) {
		c = line[i]
		if (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || (c >= '0' && c <= '9') || c == '_' || c == '-' {
			i += 1
			continue
		}
		break
	}
	j := i
	for j < len(line) && (line[j] == ' ' || line[j] == '\t' || line[j] == '\r' || line[j] == '\n') do j += 1
	if j < len(line) && line[j] == ':' do return line[:i], true
	return "", false
}

// Every top-level key with its whole block, including the comment lines
// directly above it.
@(private = "file")
top_level_spans :: proc(lines: []string) -> [dynamic]Span {
	starts: [dynamic]Span
	for line, i in lines {
		key, ok := top_key(line)
		if !ok do continue
		s := i
		for s > 0 && strings.has_prefix(strings.trim_space(lines[s - 1]), "#") do s -= 1
		append(&starts, Span{key = key, start = s})
	}
	for &s, pos in starts {
		s.end = starts[pos + 1].start if pos + 1 < len(starts) else len(lines)
	}
	return starts
}
