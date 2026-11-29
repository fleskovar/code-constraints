// XML-style comment tags (`core/tags.py`), `@cdec` annotation comments
// (`core/annotations.py`) and a Python literal evaluator.
package core

import "core:strconv"
import "core:strings"
import "core:unicode/utf8"

Tag_Instance :: struct {
	kind:        string,
	name:        string,
	attributes:  Str_Map,
	start_line:  int,
	end_line:    int,
	self_closed: bool,
}

@(private = "file")
VALID_TAG_KINDS :: [?]string{"uml-class", "uml-activity", "uml-sequence"}

@(private = "file")
valid_kind :: proc(k: string) -> bool {
	for v in VALID_TAG_KINDS do if v == k do return true
	return false
}

// Tag spans in `source`. Unbalanced or malformed tags are skipped.
find_tags :: proc(source: string, comment_prefix: string) -> [dynamic]Tag_Instance {
	prefix := strings.trim_space(comment_prefix)
	Open :: struct {
		kind:  string,
		attrs: Str_Map,
		line:  int,
	}
	stack: [dynamic]Open
	result: [dynamic]Tag_Instance
	for line, i in strings.split_lines(source) {
		lineno := i + 1
		stripped := strings.trim_space(line)
		if !strings.has_prefix(stripped, prefix) do continue
		rest := strings.trim_space(stripped[len(prefix):])
		tag_text, found := search_tag(rest)
		if !found do continue
		if strings.has_prefix(tag_text, "</") {
			kind := extract_kind(tag_text)
			if !valid_kind(kind) do continue
			if len(stack) > 0 && stack[len(stack) - 1].kind == kind {
				o := pop(&stack)
				name, _ := str_map_get(o.attrs, "name")
				append(&result, Tag_Instance{kind = o.kind, name = name, attributes = o.attrs, start_line = o.line, end_line = lineno})
			}
			continue
		}
		self_closing := strings.has_suffix(strings.trim_right_space(tag_text), "/>")
		kind, attrs, ok := parse_tag_element(tag_text)
		if !ok || !valid_kind(kind) do continue
		if self_closing {
			name, _ := str_map_get(attrs, "name")
			append(&result, Tag_Instance{kind = kind, name = name, attributes = attrs, start_line = lineno, end_line = lineno, self_closed = true})
		} else {
			append(&stack, Open{kind = kind, attrs = attrs, line = lineno})
		}
	}
	return result
}

// `<\s*/?\s*uml-[a-zA-Z-]+\b[^>]*?/?\s*>`
@(private = "file")
search_tag :: proc(s: string) -> (string, bool) {
	for i in 0 ..< len(s) {
		if s[i] != '<' do continue
		j := i + 1
		for j < len(s) && strings.is_space(rune(s[j])) do j += 1
		if j < len(s) && s[j] == '/' do j += 1
		for j < len(s) && strings.is_space(rune(s[j])) do j += 1
		if !strings.has_prefix(s[j:], "uml-") do continue
		k := j + 4
		start := k
		for k < len(s) && ((s[k] >= 'a' && s[k] <= 'z') || (s[k] >= 'A' && s[k] <= 'Z') || s[k] == '-') do k += 1
		if k == start do continue
		end := strings.index_byte(s[k:], '>')
		if end < 0 do continue
		return s[i:k + end + 1], true
	}
	return "", false
}

@(private = "file")
extract_kind :: proc(tag_text: string) -> string {
	c := strings.trim_space(tag_text)
	c = strings.trim_left(c, "<")
	c = strings.trim_right(c, ">")
	c = strings.trim_left(c, "/")
	c = strings.trim_right(c, "/")
	c = strings.trim_space(c)
	if sp := strings.index_byte(c, ' '); sp >= 0 do c = c[:sp]
	return c
}

// The element name and attributes of `<name a="1" b='2'>` / `<name ... />`,
// with the strictness of an XML parser: anything malformed is refused.
@(private = "file")
parse_tag_element :: proc(text: string) -> (name: string, attrs: Str_Map, ok: bool) {
	s := strings.trim_space(text)
	if !strings.has_prefix(s, "<") || !strings.has_suffix(s, ">") do return
	s = s[1:len(s) - 1]
	s = strings.trim_suffix(s, "/")
	i := 0
	for i < len(s) && !strings.is_space(rune(s[i])) do i += 1
	name = s[:i]
	if name == "" do return
	for {
		for i < len(s) && strings.is_space(rune(s[i])) do i += 1
		if i >= len(s) do break
		start := i
		for i < len(s) && s[i] != '=' && !strings.is_space(rune(s[i])) do i += 1
		key := s[start:i]
		for i < len(s) && strings.is_space(rune(s[i])) do i += 1
		if key == "" || i >= len(s) || s[i] != '=' do return
		i += 1
		for i < len(s) && strings.is_space(rune(s[i])) do i += 1
		if i >= len(s) || (s[i] != '"' && s[i] != '\'') do return
		q := s[i]
		end := strings.index_byte(s[i + 1:], q)
		if end < 0 do return
		value := xml_unescape(s[i + 1:i + 1 + end])
		if _, dup := str_map_get(attrs, key); dup do return
		str_map_set(&attrs, key, value)
		i += end + 2
	}
	return name, attrs, true
}

// ---------- @cdec annotations ----------

// One comment's text as a rule annotation, or false when it is not a
// recognised `@cdec` tag.
parse_annotation :: proc(text: string) -> (rule: Rule_Annotation, ok: bool) {
	from := 0
	for {
		idx := strings.index(text[from:], ANNOTATION_MARKER)
		if idx < 0 do return
		at := from + idx + len(ANNOTATION_MARKER)
		from = at
		// \s+
		j := at
		for j < len(text) && strings.is_space(rune(text[j])) do j += 1
		if j == at do continue
		// [A-Za-z_][A-Za-z0-9_]*
		k := j
		for k < len(text) && ((text[k] >= 'a' && text[k] <= 'z') || (text[k] >= 'A' && text[k] <= 'Z') || text[k] == '_' || (k > j && text[k] >= '0' && text[k] <= '9')) do k += 1
		if k == j do continue
		name := text[j:k]
		m := k
		for m < len(text) && strings.is_space(rune(text[m])) do m += 1
		args_raw := ""
		if m < len(text) && text[m] == '(' {
			args_raw = text[m:]
		} else if m != len(text) {
			// `$` also matches before one trailing newline.
			if !(m == len(text) - 1 && text[m] == '\n') do continue
		}
		spec := spec_by_annotation_name(name)
		if spec == nil do return
		rule.name = spec.id
		parse_annotation_args(args_raw, &rule)
		return rule, true
	}
}

rules_from_comments :: proc(texts: []string) -> [dynamic]Rule_Annotation {
	out: [dynamic]Rule_Annotation
	for t in texts do if r, ok := parse_annotation(t); ok do append(&out, r)
	return out
}

@(private = "file")
parse_annotation_args :: proc(raw: string, rule: ^Rule_Annotation) {
	inner := balanced_inner(raw)
	if strings.trim_space(inner) == "" do return
	for part in split_top_level(inner, ',') {
		p := strings.trim_space(part)
		if p == "" do continue
		if name, value, is_kw := split_keyword(p); is_kw {
			str_map_set(&rule.kwargs, name, strings.trim_space(value))
		} else {
			append(&rule.args, p)
		}
	}
}

// The contents of the leading balanced `(...)` group.
@(private = "file")
balanced_inner :: proc(raw_in: string) -> string {
	raw := strings.trim_left_space(raw_in)
	if !strings.has_prefix(raw, "(") do return ""
	depth := 0
	quote: byte = 0
	for i in 0 ..< len(raw) {
		ch := raw[i]
		if quote != 0 {
			if ch == quote && !(i > 0 && raw[i - 1] == '\\') do quote = 0
			continue
		}
		switch ch {
		case '"', '\'':
			quote = ch
		case '(', '[', '{':
			depth += 1
		case ')', ']', '}':
			depth -= 1
			if depth == 0 do return raw[1:i]
		}
	}
	return raw[1:]
}

// Split on `sep` outside brackets and quotes.
split_top_level :: proc(inner: string, sep: byte) -> [dynamic]string {
	parts: [dynamic]string
	depth := 0
	quote: byte = 0
	start := 0
	for i in 0 ..< len(inner) {
		ch := inner[i]
		if quote != 0 {
			if ch == quote && !(i > 0 && inner[i - 1] == '\\') do quote = 0
			continue
		}
		switch ch {
		case '"', '\'':
			quote = ch
		case '(', '[', '{':
			depth += 1
		case ')', ']', '}':
			depth -= 1
		case:
			if ch == sep && depth == 0 {
				append(&parts, inner[start:i])
				start = i + 1
			}
		}
	}
	append(&parts, inner[start:])
	return parts
}

// `name = value` at the first top-level `=` (not `==`, `!=`, `<=`, `>=`).
@(private = "file")
split_keyword :: proc(part: string) -> (name: string, value: string, ok: bool) {
	depth := 0
	quote: byte = 0
	for i in 0 ..< len(part) {
		ch := part[i]
		if quote != 0 {
			if ch == quote && !(i > 0 && part[i - 1] == '\\') do quote = 0
			continue
		}
		switch ch {
		case '"', '\'':
			quote = ch
		case '(', '[', '{':
			depth += 1
		case ')', ']', '}':
			depth -= 1
		case '=':
			if depth != 0 do continue
			if i + 1 < len(part) && part[i + 1] == '=' do continue
			if i > 0 && strings.contains_rune("!<>=", rune(part[i - 1])) do continue
			n := strings.trim_space(part[:i])
			if is_identifier(n) do return n, part[i + 1:], true
			return "", part, false
		}
	}
	return "", part, false
}

// The names in a rule argument such as `["Money"]` (Odin, Julia, C#),
// `{"Money"}` (Lua) or `['Money']` (Python): `ast.literal_eval`, then
// `{str(v) for v in value}`. An unreadable value is the empty set.
literal_set :: proc(source_text: string) -> [dynamic]string {
	out: [dynamic]string
	if source_text == "" do return out
	v, ok := py_literal_eval(strings.trim_space(source_text))
	if !ok do return out
	if l, is_list := v.(List); is_list {
		for item in l do if s := value_str(item); !contains_str(out[:], s) do append(&out, s)
	} else {
		append(&out, value_str(v))
	}
	return out
}

// ---------- Python literals ----------

@(private = "file")
Py_Lit :: struct {
	s:  string,
	i:  int,
	ok: bool,
}

// `ast.literal_eval` for strings, numbers, True/False/None and the list,
// tuple, set and dict displays. Lists, tuples and sets all become a `List`.
py_literal_eval :: proc(text: string) -> (Value, bool) {
	p := Py_Lit{s = text, ok = true}
	v := lit_value(&p)
	lit_ws(&p)
	if p.i != len(p.s) do p.ok = false
	return v, p.ok
}

@(private = "file")
lit_ws :: proc(p: ^Py_Lit) {
	for p.i < len(p.s) && strings.is_space(rune(p.s[p.i])) do p.i += 1
}

@(private = "file")
lit_value :: proc(p: ^Py_Lit) -> Value {
	lit_ws(p)
	if p.i >= len(p.s) {
		p.ok = false
		return Null{}
	}
	c := p.s[p.i]
	switch c {
	case '[', '(', '{':
		close: byte = ']' if c == '[' else (')' if c == '(' else '}')
		p.i += 1
		l: List
		m := new_map()
		is_dict := false
		for p.ok {
			lit_ws(p)
			if p.i < len(p.s) && p.s[p.i] == close {
				p.i += 1
				break
			}
			item := lit_value(p)
			lit_ws(p)
			if c == '{' && p.i < len(p.s) && p.s[p.i] == ':' {
				p.i += 1
				is_dict = true
				map_set(m, value_str(item), lit_value(p))
				lit_ws(p)
			} else {
				append(&l, item)
			}
			if p.i < len(p.s) && p.s[p.i] == ',' {
				p.i += 1
				continue
			}
			if p.i < len(p.s) && p.s[p.i] == close {
				p.i += 1
				break
			}
			p.ok = false
		}
		if c == '(' && len(l) == 1 && !strings.contains_rune(p.s[:p.i], ',') do return l[0]
		if is_dict do return m
		return l
	}
	// A string, with an optional prefix, and implicit concatenation.
	if start, is_str := lit_string_start(p.s, p.i); is_str {
		_ = start
		b := strings.builder_make()
		for {
			lit_ws(p)
			if _, more := lit_string_start(p.s, p.i); !more do break
			end := py_string_end(p.s, p.i)
			if end < 0 {
				p.ok = false
				return Null{}
			}
			text, ok := py_eval_string_literal(p.s[p.i:end])
			if !ok do p.ok = false
			strings.write_string(&b, text)
			p.i = end
		}
		return strings.to_string(b)
	}
	start := p.i
	for p.i < len(p.s) && !strings.contains_rune(",)]}: \t\n", rune(p.s[p.i])) do p.i += 1
	word := p.s[start:p.i]
	switch word {
	case "True":
		return true
	case "False":
		return false
	case "None":
		return Null{}
	}
	clean, _ := strings.remove_all(word, "_", context.temp_allocator)
	if n, ok := strconv.parse_i64(clean); ok do return n
	if f, ok := strconv.parse_f64(clean); ok do return f
	p.ok = false
	return Null{}
}

// Is there a string literal (with an optional r/b/u/f prefix) at s[i]?
@(private = "file")
lit_string_start :: proc(s: string, i: int) -> (int, bool) {
	j := i
	for j < len(s) && j - i < 2 && strings.contains_rune("rRbBuUfF", rune(s[j])) do j += 1
	if j < len(s) && (s[j] == '"' || s[j] == '\'') do return j, true
	return 0, false
}

// The end offset of the Python string literal at s[i] (prefix included).
py_string_end :: proc(s: string, i: int) -> int {
	j := i
	for j < len(s) && s[j] != '"' && s[j] != '\'' do j += 1
	if j >= len(s) do return -1
	q := s[j]
	triple := strings.has_prefix(s[j:], q == '"' ? `"""` : "'''")
	k := j + (3 if triple else 1)
	for k < len(s) {
		if s[k] == '\\' {
			k += 2
			continue
		}
		if triple {
			if strings.has_prefix(s[k:], q == '"' ? `"""` : "'''") do return k + 3
		} else if s[k] == q {
			return k + 1
		} else if s[k] == '\n' {
			return -1
		}
		k += 1
	}
	return -1
}

// The value of one Python string literal such as `r'a\b'` or `"""x"""`.
// f-strings are refused: they are not constants.
py_eval_string_literal :: proc(text: string) -> (string, bool) {
	j := 0
	raw, is_bytes := false, false
	for j < len(text) && text[j] != '"' && text[j] != '\'' {
		switch text[j] {
		case 'r', 'R':
			raw = true
		case 'b', 'B':
			is_bytes = true
		case 'f', 'F':
			return "", false
		}
		j += 1
	}
	if j >= len(text) do return "", false
	q := text[j]
	n := 3 if len(text) - j >= 6 && strings.has_prefix(text[j:], q == '"' ? `"""` : "'''") else 1
	if len(text) < j + 2 * n do return "", false
	body := text[j + n:len(text) - n]
	_ = is_bytes
	if raw do return body, true
	b := strings.builder_make()
	i := 0
	for i < len(body) {
		c := body[i]
		if c != '\\' || i + 1 >= len(body) {
			strings.write_byte(&b, c)
			i += 1
			continue
		}
		e := body[i + 1]
		i += 2
		switch e {
		case '\n':
		// line continuation
		case '\\', '\'', '"':
			strings.write_byte(&b, e)
		case 'a':
			strings.write_byte(&b, 7)
		case 'b':
			strings.write_byte(&b, 8)
		case 'f':
			strings.write_byte(&b, 12)
		case 'n':
			strings.write_byte(&b, '\n')
		case 'r':
			strings.write_byte(&b, '\r')
		case 't':
			strings.write_byte(&b, '\t')
		case 'v':
			strings.write_byte(&b, 11)
		case '0' ..= '7':
			k := i - 1
			end := k
			for end < len(body) && end - k < 3 && body[end] >= '0' && body[end] <= '7' do end += 1
			code, _ := strconv.parse_int(body[k:end], 8)
			strings.write_rune(&b, rune(code))
			i = end
		case 'x', 'u', 'U':
			width := 2 if e == 'x' else (4 if e == 'u' else 8)
			if i + width > len(body) do return "", false
			code, ok := strconv.parse_int(body[i:i + width], 16)
			if !ok do return "", false
			strings.write_rune(&b, rune(code))
			i += width
		case:
			strings.write_byte(&b, '\\')
			strings.write_byte(&b, e)
		}
	}
	return strings.to_string(b), true
}

// `inspect.cleandoc`, the cleaning `ast.get_docstring(clean=True)` applies.
py_cleandoc :: proc(doc: string) -> string {
	expanded, _ := strings.replace_all(doc, "\t", "        ")
	lines := strings.split(expanded, "\n")
	margin := max(int)
	for line in lines[1:] {
		content := len(strings.trim_left_space(line))
		if content > 0 do margin = min(margin, len(line) - content)
	}
	out: [dynamic]string
	append(&out, strings.trim_left_space(lines[0]))
	for line in lines[1:] {
		if margin == max(int) do append(&out, line)
		else do append(&out, line[min(margin, len(line)):])
	}
	for len(out) > 0 && out[len(out) - 1] == "" do pop(&out)
	for len(out) > 0 && out[0] == "" do ordered_remove(&out, 0)
	return strings.join(out[:], "\n")
}

// A string truncated to `n` characters (not bytes).
truncate_runes :: proc(s: string, n: int) -> (string, bool) {
	if utf8.rune_count_in_string(s) <= n do return s, false
	count := 0
	for _, i in s {
		if count == n do return s[:i], true
		count += 1
	}
	return s, false
}
