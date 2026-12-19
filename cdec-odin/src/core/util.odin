// Small helpers that stand in for the Python standard library: `repr()`,
// `fnmatch`, `pathlib.rglob` order, `str.format` placeholders, text files.
package core

import "core:fmt"
import "core:os"
import "core:slice"
import "core:strings"
import "core:time"
import "core:unicode"
import "core:unicode/utf8"

// ---------- strings ----------

last_segment :: proc(s: string, sep: byte = '.') -> string {
	i := strings.last_index_byte(s, sep)
	return s if i < 0 else s[i + 1:]
}

// Python `str.strip(chars)`.
strip_chars :: proc(s: string, chars: string) -> string {
	return strings.trim(s, chars)
}

contains_str :: proc(list: []string, s: string) -> bool {
	for x in list do if x == s do return true
	return false
}

// Order-preserving dedupe that drops empty strings and `drop` (the owner).
dedupe :: proc(refs: []string, drop := "") -> [dynamic]string {
	out: [dynamic]string
	for r in refs {
		if r == "" || r == drop || contains_str(out[:], r) do continue
		append(&out, r)
	}
	return out
}

sorted_strings :: proc(xs: []string) -> [dynamic]string {
	out: [dynamic]string
	for x in xs do append(&out, x)
	slice.sort(out[:])
	return out
}

join :: proc(xs: []string, sep: string) -> string {
	return strings.join(xs, sep)
}

// Python's `str.isupper()` on the first character, the test the parsers use
// for "this identifier looks like a type".
first_is_upper :: proc(s: string) -> bool {
	if s == "" do return false
	r, _ := utf8.decode_rune_in_string(s)
	return unicode.is_upper(r)
}

// `^[A-Z][A-Za-z0-9_]*$`
is_pascal_ident :: proc(s: string) -> bool {
	if s == "" || !(s[0] >= 'A' && s[0] <= 'Z') do return false
	for c in transmute([]byte)s {
		ok := (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || (c >= '0' && c <= '9') || c == '_'
		if !ok do return false
	}
	return true
}

// `[A-Za-z_][A-Za-z0-9_]*`
is_identifier :: proc(s: string) -> bool {
	if s == "" do return false
	for c, i in transmute([]byte)s {
		alpha := (c >= 'A' && c <= 'Z') || (c >= 'a' && c <= 'z') || c == '_'
		if !alpha && !(i > 0 && c >= '0' && c <= '9') do return false
	}
	return true
}

// Python `" ".join(s.split())`: collapse every run of whitespace.
collapse_ws :: proc(s: string) -> string {
	b := strings.builder_make()
	pending := false
	for r in s {
		if strings.is_space(r) {
			pending = strings.builder_len(b) > 0
			continue
		}
		if pending do strings.write_byte(&b, ' ')
		pending = false
		strings.write_rune(&b, r)
	}
	return strings.to_string(b)
}

// Strip one layer of matching quotes.
unquote_once :: proc(raw: string) -> string {
	t := strings.trim_space(raw)
	if len(t) >= 2 && t[0] == t[len(t) - 1] && (t[0] == '"' || t[0] == '\'') do return t[1:len(t) - 1]
	return t
}

// `'Order'` and `"Order"` are `Order`.
unquote_all :: proc(text: string) -> string {
	t := strings.trim_space(text)
	for len(t) >= 2 && t[0] == t[len(t) - 1] && (t[0] == '\'' || t[0] == '"') {
		t = strings.trim_space(t[1:len(t) - 1])
	}
	return t
}

// Python `str.format(**fmt)` for the `message:` templates: `{name}` is
// replaced and `{{`/`}}` are literal braces. An unknown placeholder returns
// the template unchanged, as the Python code does on KeyError.
format_template :: proc(template: string, keys: []string, values: []string) -> string {
	b := strings.builder_make()
	i := 0
	for i < len(template) {
		c := template[i]
		if c == '{' && i + 1 < len(template) && template[i + 1] == '{' {
			strings.write_byte(&b, '{')
			i += 2
			continue
		}
		if c == '}' && i + 1 < len(template) && template[i + 1] == '}' {
			strings.write_byte(&b, '}')
			i += 2
			continue
		}
		if c == '{' {
			end := strings.index_byte(template[i:], '}')
			if end < 0 do return template
			name := template[i + 1:i + end]
			// `{name!r}` / `{name:fmt}`: keep the field name only.
			if cut := strings.index_any(name, "!:"); cut >= 0 do name = name[:cut]
			found := false
			for k, j in keys {
				if k == name {
					strings.write_string(&b, values[j])
					found = true
					break
				}
			}
			if !found do return template
			i += end + 1
			continue
		}
		strings.write_byte(&b, c)
		i += 1
	}
	return strings.to_string(b)
}

// ---------- Python repr() ----------

// `repr(s)` for a Python str. The fingerprints hash it, so it has to match
// CPython byte for byte or every recorded lock digest would move.
py_repr :: proc(s: string, allocator := context.allocator) -> string {
	quote: byte = '\''
	if strings.contains_rune(s, '\'') && !strings.contains_rune(s, '"') do quote = '"'
	b := strings.builder_make(allocator)
	strings.write_byte(&b, quote)
	for r in s {
		switch {
		case r == rune(quote) || r == '\\':
			strings.write_byte(&b, '\\')
			strings.write_rune(&b, r)
		case r == '\t':
			strings.write_string(&b, `\t`)
		case r == '\n':
			strings.write_string(&b, `\n`)
		case r == '\r':
			strings.write_string(&b, `\r`)
		case r < ' ' || r == 0x7f:
			fmt.sbprintf(&b, "\\x%02x", r)
		case r < 0x7f:
			strings.write_rune(&b, r)
		case !py_isprintable(r):
			if r < 0x100 do fmt.sbprintf(&b, "\\x%02x", r)
			else if r < 0x10000 do fmt.sbprintf(&b, "\\u%04x", r)
			else do fmt.sbprintf(&b, "\\U%08x", r)
		case:
			strings.write_rune(&b, r)
		}
	}
	strings.write_byte(&b, quote)
	return strings.to_string(b)
}

// `str.isprintable()` for one non-ASCII character: everything except the
// control, format, separator, surrogate and private-use categories.
// ponytail: unassigned code points (category Cn) count as printable here;
// CPython escapes them. They do not occur in real source text.
py_isprintable :: proc(r: rune) -> bool {
	switch r {
	case 0x80 ..= 0xa0, 0xad, 0x600 ..= 0x605, 0x61c, 0x6dd, 0x70f, 0x890, 0x891, 0x8e2, 0x1680, 0x180e:
		return false
	case 0x2000 ..= 0x200f, 0x2028 ..= 0x202f, 0x205f ..= 0x2064, 0x2066 ..= 0x206f, 0x3000:
		return false
	case 0xd800 ..= 0xf8ff, 0xfeff, 0xfff9 ..= 0xfffb, 0x110bd, 0x110cd, 0x13430 ..= 0x1343f:
		return false
	case 0x1bca0 ..= 0x1bca3, 0x1d173 ..= 0x1d17a, 0xe0001, 0xe0020 ..= 0xe007f, 0xf0000 ..= 0x10ffff:
		return false
	}
	return true
}

// ---------- fnmatch ----------

// `fnmatch.fnmatchcase`: `*`, `?`, `[seq]`, `[!seq]`, case-sensitive.
fnmatch :: proc(name, pattern: string) -> bool {
	n := utf8.string_to_runes(name, context.temp_allocator)
	p := utf8.string_to_runes(pattern, context.temp_allocator)
	return fnmatch_runes(n, p)
}

@(private)
fnmatch_runes :: proc(n, p: []rune) -> bool {
	ni, pi := 0, 0
	star_p, star_n := -1, -1
	for ni < len(n) {
		if pi < len(p) {
			switch p[pi] {
			case '*':
				star_p, star_n = pi, ni
				pi += 1
				continue
			case '?':
				ni += 1
				pi += 1
				continue
			case '[':
				if ok, next, matched := class_match(p, pi, n[ni]); ok {
					if matched {
						ni += 1
						pi = next
						continue
					}
				} else if n[ni] == '[' {
					ni += 1
					pi += 1
					continue
				}
			case:
				if p[pi] == n[ni] {
					ni += 1
					pi += 1
					continue
				}
			}
		}
		if star_p >= 0 {
			pi = star_p + 1
			star_n += 1
			ni = star_n
			continue
		}
		return false
	}
	for pi < len(p) && p[pi] == '*' do pi += 1
	return pi == len(p)
}

// A `[...]` class at p[start]. `ok` is false when the bracket is unclosed
// (then fnmatch reads it as a literal `[`).
@(private)
class_match :: proc(p: []rune, start: int, c: rune) -> (ok: bool, next: int, matched: bool) {
	i := start + 1
	negate := false
	if i < len(p) && p[i] == '!' {
		negate = true
		i += 1
	}
	first := true
	hit := false
	for i < len(p) {
		if p[i] == ']' && !first {
			return true, i + 1, hit != negate
		}
		first = false
		lo := p[i]
		if i + 2 < len(p) && p[i + 1] == '-' && p[i + 2] != ']' {
			if lo <= c && c <= p[i + 2] do hit = true
			i += 3
			continue
		}
		if lo == c do hit = true
		i += 1
	}
	return false, start, false
}

// The glob semantics of the rules: `*` crosses dots, and `pkg.**` also
// matches `pkg` itself. Twin of `match_any_glob` in lint/rules/base.py and
// lock/model.py, which are one function here.
match_any_glob :: proc(name: string, patterns: []string) -> bool {
	for p in patterns {
		pat, _ := strings.replace_all(p, "**", "*", context.temp_allocator)
		if fnmatch(name, pat) do return true
		if strings.has_suffix(p, ".**") && fnmatch(name, pat[:len(pat) - 2]) do return true
	}
	return false
}

// ---------- files ----------

Source_File :: struct {
	abs: string, // absolute path, OS separators
	rel: string, // relative to the walked root, forward slashes: the location
	mod: string, // relative to the listed folder: the package name comes from it
}

// The folders of the codebase when `source:` lists several (absolute paths inside
// the root). Empty: the root is the one folder. One process analyzes one
// codebase, so the engine commands set it once (`core/sources.py`, SourceTree).
source_folders: []string

// `sorted(root.rglob("*<suffix>"))` with the parsers' skip rule:
// a file is skipped when any part of its absolute path is in `skip_dirs`, or
// when its name is in `skip_names`. Symlinked folders are not followed.
// With several folders, a nested one is read once, as a folder of its own.
walk_source_files :: proc(root: string, suffixes: []string, skip_dirs: []string, skip_names: []string = nil) -> [dynamic]Source_File {
	out: [dynamic]Source_File
	only_root := []string{root}
	next: for folder in (source_folders if len(source_folders) > 0 else only_root) {
		// The parts of the folder count too, exactly as in the Python parsers.
		for part in path_parts(folder) do if contains_str(skip_dirs, part) do continue next
		prefix, _ := rel_inside(root, folder)
		walk_dir(folder, prefix, "", suffixes, skip_dirs, skip_names, &out)
	}
	slice.sort_by(out[:], proc(a, b: Source_File) -> bool {return path_less(a.rel, b.rel)})
	return out
}

@(private)
walk_dir :: proc(abs, rel, mod: string, suffixes, skip_dirs, skip_names: []string, out: ^[dynamic]Source_File) {
	entries, err := os.read_all_directory_by_path(abs, context.allocator)
	if err != nil do return
	for e in entries {
		child_rel := e.name if rel == "" else fmt.aprintf("%s/%s", rel, e.name)
		child_mod := e.name if mod == "" else fmt.aprintf("%s/%s", mod, e.name)
		#partial switch e.type {
		case .Directory:
			if contains_str(skip_dirs, e.name) do continue
			if is_source_folder(e.fullpath) do continue
			walk_dir(e.fullpath, child_rel, child_mod, suffixes, skip_dirs, skip_names, out)
		case .Regular:
			if contains_str(skip_names, e.name) do continue
			if !has_any_suffix(e.name, suffixes) do continue
			append(out, Source_File{abs = e.fullpath, rel = child_rel, mod = child_mod})
		}
	}
}

@(private)
is_source_folder :: proc(abs: string) -> bool {
	for f in source_folders do if rel, inside := rel_inside(f, abs); inside && rel == "" do return true
	return false
}

// The path of `path` relative to `folder`, with forward slashes; "" for the
// folder itself. `inside` is false for a path outside the folder.
rel_inside :: proc(folder, path: string) -> (rel: string, inside: bool) {
	base := strings.trim_right(to_slash(folder), "/")
	p := strings.trim_right(to_slash(path), "/")
	x, y := base, p
	when ODIN_OS == .Windows do x, y = strings.to_lower(base), strings.to_lower(p)
	if x == y do return "", true
	if !strings.has_prefix(y, strings.concatenate({x, "/"})) do return "", false
	return p[len(base) + 1:], true
}

// The path that gives the package name of a file: relative to the innermost
// listed folder that holds it.
module_of :: proc(root, path: string) -> (mod: string, inside: bool) {
	if len(source_folders) == 0 do return rel_inside(root, path)
	for f in source_folders {
		if rel, ok := rel_inside(f, path); ok && (!inside || len(rel) < len(mod)) do mod, inside = rel, true
	}
	return mod, inside
}

has_any_suffix :: proc(name: string, suffixes: []string) -> bool {
	lower := strings.to_lower(name, context.temp_allocator) when ODIN_OS == .Windows else name
	for s in suffixes do if strings.has_suffix(lower, s) do return true
	return false
}

// Python `PurePath.__lt__`: compare part by part, case-insensitively on Windows.
path_less :: proc(a, b: string) -> bool {
	pa := strings.split(a, "/", context.temp_allocator)
	pb := strings.split(b, "/", context.temp_allocator)
	for i in 0 ..< min(len(pa), len(pb)) {
		x, y := pa[i], pb[i]
		when ODIN_OS == .Windows {
			x = strings.to_lower(x, context.temp_allocator)
			y = strings.to_lower(y, context.temp_allocator)
		}
		if x != y do return x < y
	}
	return len(pa) < len(pb)
}

path_parts :: proc(path: string) -> []string {
	norm, _ := strings.replace_all(path, "\\", "/", context.temp_allocator)
	return strings.split(norm, "/", context.temp_allocator)
}

// The directory parts of a relative path (`a/b/c.py` -> [a, b]).
rel_dir_parts :: proc(rel: string) -> []string {
	parts := strings.split(rel, "/")
	return parts[:len(parts) - 1]
}

// `Path(rel).stem`
path_stem :: proc(rel: string) -> string {
	name := last_segment(rel, '/')
	if strings.has_prefix(name, ".") && strings.count(name, ".") == 1 do return name
	dot := strings.last_index_byte(name, '.')
	return name if dot <= 0 else name[:dot]
}

// `Path(p).suffix`
path_suffix :: proc(p: string) -> string {
	name := last_segment(to_slash(p), '/')
	dot := strings.last_index_byte(name, '.')
	return "" if dot <= 0 else name[dot:]
}

to_slash :: proc(p: string) -> string {
	out, _ := strings.replace_all(p, "\\", "/")
	return out
}

// The package of a file from its folders: `a/b/c.py` -> `a.b`, else `__root__`.
package_from_rel :: proc(rel: string) -> string {
	parts := rel_dir_parts(rel)
	if len(parts) == 0 do return "__root__"
	return strings.join(parts, ".")
}

absolute_path :: proc(p: string) -> string {
	abs, err := os.get_absolute_path(p, context.allocator)
	if err != nil do return p
	return abs
}

join_path :: proc(parts: ..string) -> string {
	out, _ := os.join_path(parts, context.allocator)
	return out
}

parent_dir :: proc(p: string) -> string {
	return os.dir(p)
}

read_bytes :: proc(path: string) -> (data: []byte, ok: bool) {
	d, err := os.read_entire_file_from_path(path, context.allocator)
	return d, err == nil
}

// A text file with Python's universal-newline reading: `\r\n` becomes `\n`.
read_text :: proc(path: string) -> (text: string, ok: bool) {
	data, read_ok := read_bytes(path)
	if !read_ok do return "", false
	s := string(data)
	if strings.has_prefix(s, "\xef\xbb\xbf") do s = s[3:]
	if strings.contains_rune(s, '\r') {
		s, _ = strings.replace_all(s, "\r\n", "\n")
		s, _ = strings.replace_all(s, "\r", "\n")
	}
	return s, true
}

// `Path.write_text`: on Windows Python writes `\n` as `\r\n`, so the files
// it writes (rules.yaml, .json models) keep their line endings with this port.
write_text :: proc(path, text: string) -> bool {
	make_parent_dirs(path)
	out := text
	when ODIN_OS == .Windows {
		out, _ = strings.replace_all(text, "\n", "\r\n")
	}
	return os.write_entire_file_from_string(path, out) == nil
}

// A file written byte for byte (lxml writes the XMI in binary mode).
write_bytes :: proc(path: string, data: []byte) -> bool {
	make_parent_dirs(path)
	return os.write_entire_file_from_bytes(path, data) == nil
}

make_parent_dirs :: proc(path: string) {
	dir := os.dir(path)
	if dir != "" && dir != "." && !os.exists(dir) do os.make_directory_all(dir)
}

is_file :: proc(path: string) -> bool {return os.is_file(path)}
is_dir :: proc(path: string) -> bool {return os.is_dir(path)}

// ---------- time / identity ----------

// `datetime.now(UTC).replace(microsecond=0).isoformat()`
now_stamp :: proc() -> string {
	t := time.now()
	y, mo, d := time.date(t)
	h, mi, s := time.clock(t)
	return fmt.aprintf("%04d-%02d-%02dT%02d:%02d:%02d+00:00", y, int(mo), d, h, mi, s)
}

get_env :: proc(key: string) -> string {
	return strings.trim_space(os.get_env(key, context.allocator))
}

// The person at the keyboard, as `provenance.actor`.
actor :: proc() -> string {
	for key in ([]string{"CDEC_ACTOR", "GIT_AUTHOR_NAME", "USERNAME", "USER"}) {
		if v := get_env(key); v != "" do return v
	}
	return ""
}
