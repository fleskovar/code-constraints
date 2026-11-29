// A YAML reader and writer for `.cdec/rules.yaml`.
//
// The reader covers the YAML that people write in a config file: block
// mappings and sequences (also indentless and compact `- key: v`), flow
// collections, plain / single / double quoted scalars, `|` and `>` block
// scalars, and comments. Plain scalars resolve with the YAML 1.1 rules of
// PyYAML's `safe_load`, so `off` is False and `012` is 10, as in the Python tool.
// ponytail: anchors, aliases and complex keys are refused with an error.
//
// The writer reproduces `yaml.safe_dump(..., sort_keys=False,
// default_flow_style=False, allow_unicode=True, width=100000)`, because the
// tool-managed tail of rules.yaml must not change bytes between the two tools.
package core

import "core:fmt"
import "core:math"
import "core:strconv"
import "core:strings"
import "core:unicode/utf8"

@(private = "file")
Line :: struct {
	indent:  int,
	text:    string, // the content after the indent
	raw:     string,
	blank:   bool, // empty or a comment only
	number:  int,
}

@(private = "file")
Parser :: struct {
	lines: []Line,
	pos:   int,
	err:   string,
}

yaml_parse :: proc(text: string) -> (v: Value, err: string) {
	raw_lines := strings.split_lines(text)
	lines := make([]Line, len(raw_lines))
	n := 0
	for raw, i in raw_lines {
		if raw == "..." do break
		ind := 0
		for ind < len(raw) && raw[ind] == ' ' do ind += 1
		content := raw[ind:]
		stripped := strings.trim_right(strip_comment(content), " \t")
		blank := strings.trim_space(stripped) == ""
		if ind == 0 && (strings.has_prefix(raw, "%") || raw == "---" || strings.has_prefix(raw, "--- ")) {
			if raw == "---" || strings.trim_space(raw[3:]) == "" || strings.has_prefix(raw, "%") {
				blank = true
			} else {
				content = strings.trim_left(raw[3:], " ")
				ind = 0
			}
		}
		lines[n] = Line{indent = ind, text = content, raw = raw, blank = blank, number = i + 1}
		n += 1
	}
	p := Parser{lines = lines[:n]}
	skip_blank(&p)
	if p.pos >= len(p.lines) do return Null{}, ""
	v = parse_node(&p, -1)
	skip_blank(&p)
	if p.err == "" && p.pos < len(p.lines) {
		fail(&p, p.lines[p.pos].number, "unexpected content")
	}
	return v, p.err
}

@(private = "file")
fail :: proc(p: ^Parser, line: int, msg: string) {
	if p.err == "" do p.err = fmt.aprintf("line %d: %s", line, msg)
}

@(private = "file")
skip_blank :: proc(p: ^Parser) {
	for p.pos < len(p.lines) && p.lines[p.pos].blank do p.pos += 1
}

// Remove a comment: `#` at the start or after whitespace, outside quotes.
@(private = "file")
strip_comment :: proc(s: string) -> string {
	quote: byte = 0
	for i in 0 ..< len(s) {
		c := s[i]
		if quote != 0 {
			if c == quote {
				if quote == '\'' && i + 1 < len(s) && s[i + 1] == '\'' do continue
				if quote == '"' && i > 0 && s[i - 1] == '\\' do continue
				quote = 0
			}
			continue
		}
		if (c == '"' || c == '\'') && (i == 0 || s[i - 1] == ' ' || s[i - 1] == '\t' || s[i - 1] == '[' || s[i - 1] == '{' || s[i - 1] == ',' || s[i - 1] == ':' || s[i - 1] == '-') {
			quote = c
			continue
		}
		if c == '#' && (i == 0 || s[i - 1] == ' ' || s[i - 1] == '\t') do return s[:i]
	}
	return s
}

@(private = "file")
is_seq_item :: proc(text: string) -> bool {
	return text == "-" || strings.has_prefix(text, "- ") || strings.has_prefix(text, "-\t")
}

// The offset of the `:` that makes `text` a mapping entry, or -1.
@(private = "file")
mapping_colon :: proc(text: string) -> int {
	if text == "" do return -1
	c0 := text[0]
	if c0 == '[' || c0 == '{' || c0 == '|' || c0 == '>' do return -1
	if c0 == '"' || c0 == '\'' {
		end := quoted_end(text)
		if end < 0 do return -1
		rest := text[end:]
		ws := 0
		for ws < len(rest) && rest[ws] == ' ' do ws += 1
		if ws < len(rest) && rest[ws] == ':' && (ws + 1 == len(rest) || rest[ws + 1] == ' ' || rest[ws + 1] == '\t') do return end + ws
		return -1
	}
	for i in 0 ..< len(text) {
		if text[i] == ':' && (i + 1 == len(text) || text[i + 1] == ' ' || text[i + 1] == '\t') do return i
		if text[i] == '#' && i > 0 && (text[i - 1] == ' ' || text[i - 1] == '\t') do return -1
	}
	return -1
}

// The index after the closing quote of a quoted scalar starting at text[0].
@(private = "file")
quoted_end :: proc(text: string) -> int {
	q := text[0]
	i := 1
	for i < len(text) {
		c := text[i]
		if q == '\'' && c == '\'' {
			if i + 1 < len(text) && text[i + 1] == '\'' {
				i += 2
				continue
			}
			return i + 1
		}
		if q == '"' && c == '\\' {
			i += 2
			continue
		}
		if q == '"' && c == '"' do return i + 1
		i += 1
	}
	return -1
}

// A node whose first line is at p.pos, more indented than `parent`.
@(private = "file")
parse_node :: proc(p: ^Parser, parent: int) -> Value {
	skip_blank(p)
	if p.pos >= len(p.lines) || p.err != "" do return Null{}
	line := p.lines[p.pos]
	if line.indent <= parent do return Null{}
	text := strings.trim_right(strip_comment(line.text), " \t")
	if is_seq_item(text) do return parse_sequence(p, line.indent)
	if mapping_colon(text) >= 0 do return parse_mapping(p, line.indent)
	// A scalar or a flow collection that fills the node.
	p.pos += 1
	return parse_inline(p, text, line.indent - 1, line.number)
}

@(private = "file")
parse_mapping :: proc(p: ^Parser, indent: int) -> Value {
	m := new_map()
	for p.err == "" {
		skip_blank(p)
		if p.pos >= len(p.lines) do break
		line := p.lines[p.pos]
		if line.indent != indent do break
		text := strings.trim_right(strip_comment(line.text), " \t")
		colon := mapping_colon(text)
		if colon < 0 {
			if line.indent == indent && !is_seq_item(text) do fail(p, line.number, "expected a 'key: value' entry")
			break
		}
		key_text := strings.trim_space(text[:colon])
		if strings.has_prefix(key_text, "? ") || key_text == "?" {
			fail(p, line.number, "complex mapping keys are not supported")
			break
		}
		key := value_str(resolve_key(key_text))
		rest := strings.trim_left(text[colon + 1:], " \t")
		p.pos += 1
		value: Value = Null{}
		if rest == "" {
			// A nested block: more indented, or an indentless sequence.
			skip_blank(p)
			if p.pos < len(p.lines) {
				next := p.lines[p.pos]
				next_text := strings.trim_right(strip_comment(next.text), " \t")
				if next.indent > indent {
					value = parse_node(p, indent)
				} else if next.indent == indent && is_seq_item(next_text) {
					value = parse_sequence(p, indent)
				}
			}
		} else if rest[0] == '|' || rest[0] == '>' {
			// The header keeps its comment, so read it from the raw text.
			header := strings.trim_space(strip_comment(strings.trim_left(line.text[colon + 1:], " \t")))
			value = parse_block_scalar(p, header, indent)
		} else {
			value = parse_inline(p, rest, indent, line.number)
		}
		map_set(m, key, value)
	}
	return m
}

@(private = "file")
parse_sequence :: proc(p: ^Parser, indent: int) -> Value {
	l: List
	for p.err == "" {
		skip_blank(p)
		if p.pos >= len(p.lines) do break
		line := p.lines[p.pos]
		text := strings.trim_right(strip_comment(line.text), " \t")
		if line.indent != indent || !is_seq_item(text) do break
		after := line.text[1:]
		offset := 1
		for offset - 1 < len(after) && (after[offset - 1] == ' ' || after[offset - 1] == '\t') do offset += 1
		item_text := strings.trim_right(strip_comment(line.text[offset:]), " \t")
		if item_text == "" {
			p.pos += 1
			append(&l, parse_node(p, indent))
			continue
		}
		// Compact form: `- key: v` or `- - x`. The rest of the line is a node
		// at the column where its text starts.
		p.lines[p.pos].indent = indent + offset
		p.lines[p.pos].text = line.text[offset:]
		if is_seq_item(item_text) || mapping_colon(item_text) >= 0 {
			append(&l, parse_node(p, indent))
		} else if item_text[0] == '|' || item_text[0] == '>' {
			p.pos += 1
			append(&l, parse_block_scalar(p, item_text, indent))
		} else {
			p.pos += 1
			append(&l, parse_inline(p, item_text, indent, line.number))
		}
	}
	return l
}

// A value written on the line of its key, with continuation lines that are
// more indented than `parent` (a long flow list, a folded quoted string).
@(private = "file")
parse_inline :: proc(p: ^Parser, first: string, parent: int, number: int) -> Value {
	text := first
	if strings.has_prefix(text, "&") || strings.has_prefix(text, "*") {
		fail(p, number, "anchors and aliases are not supported")
		return Null{}
	}
	tag := ""
	if strings.has_prefix(text, "!") {
		sp := strings.index_any(text, " \t")
		tag = text if sp < 0 else text[:sp]
		text = "" if sp < 0 else strings.trim_left(text[sp:], " \t")
	}
	gather :: proc(p: ^Parser, parent: int) -> [dynamic]string {
		out: [dynamic]string
		for p.pos < len(p.lines) {
			l := p.lines[p.pos]
			if !l.blank && l.indent <= parent do break
			if l.blank && strings.trim_space(l.raw) != "" && strings.has_prefix(strings.trim_space(l.raw), "#") {
				p.pos += 1
				continue
			}
			append(&out, l.raw)
			p.pos += 1
		}
		// Trailing blank lines belong to the next node.
		for len(out) > 0 && strings.trim_space(out[len(out) - 1]) == "" {
			pop(&out)
			p.pos -= 1
		}
		return out
	}
	if text == "" do return Null{}
	switch text[0] {
	case '[', '{':
		joined := text
		if !flow_balanced(joined) {
			more := gather(p, parent)
			parts: [dynamic]string
			append(&parts, joined)
			for m in more do append(&parts, strings.trim_space(strip_comment(m)))
			joined = strings.join(parts[:], " ")
		}
		fp := Flow{s = joined}
		v := flow_value(&fp)
		if fp.err != "" do fail(p, number, fp.err)
		return v
	case '"', '\'':
		joined := text
		if quoted_end(joined) < 0 {
			more := gather(p, parent)
			b := strings.builder_make()
			strings.write_string(&b, joined)
			for m in more {
				strings.write_byte(&b, '\n')
				strings.write_string(&b, m)
			}
			joined = strings.to_string(b)
		}
		end := quoted_end(joined)
		if end < 0 {
			fail(p, number, "unterminated quoted scalar")
			return Null{}
		}
		if strings.trim_space(strip_comment(joined[end:])) != "" {
			fail(p, number, "unexpected text after a quoted scalar")
		}
		return unquote_scalar(joined[:end])
	}
	// A plain scalar, maybe folded over the next lines.
	more := gather(p, parent)
	plain := text
	if len(more) > 0 {
		parts: [dynamic]string
		append(&parts, text)
		for m in more {
			t := strings.trim_space(strip_comment(m))
			append(&parts, t)
		}
		plain = fold_lines(parts[:])
	}
	if tag == "!!str" || tag == "!str" do return plain
	return resolve_plain(plain)
}

// Join the lines of a multi-line plain or quoted scalar: one line break is a
// space, a blank line is a line break.
@(private = "file")
fold_lines :: proc(parts: []string) -> string {
	b := strings.builder_make()
	pending_breaks := 0
	for t, i in parts {
		if t == "" && i > 0 {
			pending_breaks += 1
			continue
		}
		if i > 0 {
			if pending_breaks > 0 {
				for _ in 0 ..< pending_breaks do strings.write_byte(&b, '\n')
			} else {
				strings.write_byte(&b, ' ')
			}
		}
		pending_breaks = 0
		strings.write_string(&b, t)
	}
	return strings.to_string(b)
}

@(private = "file")
flow_balanced :: proc(s: string) -> bool {
	depth := 0
	quote: byte = 0
	for i in 0 ..< len(s) {
		c := s[i]
		if quote != 0 {
			if c == quote do quote = 0
			continue
		}
		switch c {
		case '"', '\'':
			quote = c
		case '[', '{':
			depth += 1
		case ']', '}':
			depth -= 1
		}
	}
	return depth <= 0
}

@(private = "file")
parse_block_scalar :: proc(p: ^Parser, header: string, parent: int) -> Value {
	literal := header[0] == '|'
	chomp := ' '
	explicit := 0
	for c in header[1:] {
		switch c {
		case '-', '+':
			chomp = c
		case '1' ..= '9':
			explicit = int(c - '0')
		}
	}
	// Content lines: blank, or more indented than the parent.
	start := p.pos
	for p.pos < len(p.lines) {
		l := p.lines[p.pos]
		if strings.trim_space(l.raw) != "" && l.indent <= parent do break
		p.pos += 1
	}
	raw: [dynamic]string
	for l in p.lines[start:p.pos] do append(&raw, l.raw)
	content_indent := parent + explicit if explicit > 0 else -1
	if content_indent < 0 {
		for r in raw {
			if strings.trim_space(r) == "" do continue
			n := 0
			for n < len(r) && r[n] == ' ' do n += 1
			content_indent = n
			break
		}
	}
	if content_indent < 0 do content_indent = parent + 1
	lines: [dynamic]string
	for r in raw {
		if len(r) >= content_indent do append(&lines, r[content_indent:])
		else do append(&lines, strings.trim_left(r, " "))
	}
	// Trailing blank lines are chomping material, not content.
	trailing := 0
	for len(lines) > 0 && strings.trim_space(lines[len(lines) - 1]) == "" {
		pop(&lines)
		trailing += 1
	}
	b := strings.builder_make()
	if literal {
		for l, i in lines {
			if i > 0 do strings.write_byte(&b, '\n')
			strings.write_string(&b, l)
		}
	} else {
		prev_more := false
		for l, i in lines {
			more := strings.has_prefix(l, " ") || strings.has_prefix(l, "\t")
			if i > 0 {
				if l == "" || lines[i - 1] == "" || more || prev_more do strings.write_byte(&b, '\n')
				else do strings.write_byte(&b, ' ')
			}
			prev_more = more
			strings.write_string(&b, l)
		}
	}
	out := strings.to_string(b)
	if len(lines) == 0 do return "" if chomp != '+' else strings.repeat("\n", trailing)
	switch chomp {
	case '-':
		return out
	case '+':
		return strings.concatenate({out, "\n", strings.repeat("\n", trailing)})
	}
	return strings.concatenate({out, "\n"})
}

// ---------- flow collections ----------

@(private = "file")
Flow :: struct {
	s:   string,
	i:   int,
	err: string,
}

@(private = "file")
flow_ws :: proc(f: ^Flow) {
	for f.i < len(f.s) && (f.s[f.i] == ' ' || f.s[f.i] == '\t' || f.s[f.i] == '\n') do f.i += 1
}

@(private = "file")
flow_value :: proc(f: ^Flow) -> Value {
	flow_ws(f)
	if f.i >= len(f.s) {
		f.err = "unexpected end of a flow collection"
		return Null{}
	}
	switch f.s[f.i] {
	case '[':
		f.i += 1
		l: List
		for f.err == "" {
			flow_ws(f)
			if f.i < len(f.s) && f.s[f.i] == ']' {
				f.i += 1
				return l
			}
			append(&l, flow_value(f))
			flow_ws(f)
			if f.i < len(f.s) && f.s[f.i] == ',' {
				f.i += 1
				continue
			}
			if f.i < len(f.s) && f.s[f.i] == ']' {
				f.i += 1
				return l
			}
			f.err = "expected ',' or ']' in a flow sequence"
		}
		return l
	case '{':
		f.i += 1
		m := new_map()
		for f.err == "" {
			flow_ws(f)
			if f.i < len(f.s) && f.s[f.i] == '}' {
				f.i += 1
				return m
			}
			key := flow_value(f)
			flow_ws(f)
			val: Value = Null{}
			if f.i < len(f.s) && f.s[f.i] == ':' {
				f.i += 1
				flow_ws(f)
				if f.i < len(f.s) && f.s[f.i] != ',' && f.s[f.i] != '}' do val = flow_value(f)
			}
			map_set(m, value_str(key), val)
			flow_ws(f)
			if f.i < len(f.s) && f.s[f.i] == ',' {
				f.i += 1
				continue
			}
			if f.i < len(f.s) && f.s[f.i] == '}' {
				f.i += 1
				return m
			}
			f.err = "expected ',' or '}' in a flow mapping"
		}
		return m
	case '"', '\'':
		end := quoted_end(f.s[f.i:])
		if end < 0 {
			f.err = "unterminated quoted scalar"
			return Null{}
		}
		v := unquote_scalar(f.s[f.i:f.i + end])
		f.i += end
		return v
	}
	start := f.i
	for f.i < len(f.s) {
		c := f.s[f.i]
		if c == ',' || c == ']' || c == '}' do break
		if c == ':' && (f.i + 1 >= len(f.s) || f.s[f.i + 1] == ' ' || f.s[f.i + 1] == ',' || f.s[f.i + 1] == '}' || f.s[f.i + 1] == ']') do break
		f.i += 1
	}
	return resolve_plain(strings.trim_space(f.s[start:f.i]))
}

// ---------- scalars ----------

// A quoted scalar with its quotes, as written (may span lines).
@(private = "file")
unquote_scalar :: proc(text: string) -> string {
	q := text[0]
	inner := text[1:len(text) - 1]
	if strings.contains_rune(inner, '\n') {
		parts := strings.split(inner, "\n")
		for &pt, i in parts {
			if i > 0 do pt = strings.trim_left(pt, " \t")
			if i < len(parts) - 1 do pt = strings.trim_right(pt, " \t")
		}
		inner = fold_lines(parts)
	}
	if q == '\'' {
		out, _ := strings.replace_all(inner, "''", "'")
		return out
	}
	b := strings.builder_make()
	i := 0
	for i < len(inner) {
		c := inner[i]
		if c != '\\' || i + 1 >= len(inner) {
			strings.write_byte(&b, c)
			i += 1
			continue
		}
		e := inner[i + 1]
		i += 2
		switch e {
		case '0':
			strings.write_byte(&b, 0)
		case 'a':
			strings.write_byte(&b, 7)
		case 'b':
			strings.write_byte(&b, 8)
		case 't', '\t':
			strings.write_byte(&b, '\t')
		case 'n':
			strings.write_byte(&b, '\n')
		case 'v':
			strings.write_byte(&b, 11)
		case 'f':
			strings.write_byte(&b, 12)
		case 'r':
			strings.write_byte(&b, '\r')
		case 'e':
			strings.write_byte(&b, 27)
		case ' ', '"', '/', '\\':
			strings.write_byte(&b, e)
		case 'N':
			strings.write_rune(&b, 0x85)
		case '_':
			strings.write_rune(&b, 0xa0)
		case 'L':
			strings.write_rune(&b, 0x2028)
		case 'P':
			strings.write_rune(&b, 0x2029)
		case 'x', 'u', 'U':
			n := 2 if e == 'x' else (4 if e == 'u' else 8)
			if i + n <= len(inner) {
				code, _ := strconv.parse_int(inner[i:i + n], 16)
				strings.write_rune(&b, rune(code))
				i += n
			}
		case:
			strings.write_byte(&b, '\\')
			strings.write_byte(&b, e)
		}
	}
	return strings.to_string(b)
}

@(private = "file")
resolve_key :: proc(text: string) -> Value {
	if text != "" && (text[0] == '"' || text[0] == '\'') do return unquote_scalar(text)
	return resolve_plain(text)
}

// The YAML 1.1 implicit types of PyYAML's SafeLoader.
resolve_plain :: proc(s: string) -> Value {
	switch s {
	case "", "~", "null", "Null", "NULL":
		return Null{}
	case "yes", "Yes", "YES", "true", "True", "TRUE", "on", "On", "ON":
		return true
	case "no", "No", "NO", "false", "False", "FALSE", "off", "Off", "OFF":
		return false
	}
	if n, ok := yaml_int(s); ok do return n
	if f, ok := yaml_float(s); ok do return f
	return s
}

// Does a plain scalar with this text read back as something other than a
// string? (The emitter quotes such strings.)
@(private = "file")
plain_is_not_str :: proc(s: string) -> bool {
	if _, is_str := resolve_plain(s).(string); !is_str do return true
	return s == "<<" || s == "=" || is_timestamp(s)
}

@(private = "file")
yaml_int :: proc(s: string) -> (i64, bool) {
	t := s
	neg := false
	if strings.has_prefix(t, "-") || strings.has_prefix(t, "+") {
		neg = t[0] == '-'
		t = t[1:]
	}
	if t == "" do return 0, false
	clean, _ := strings.remove_all(t, "_", context.temp_allocator)
	base := 10
	digits := clean
	switch {
	case strings.has_prefix(t, "0b"):
		base, digits = 2, clean[2:]
	case strings.has_prefix(t, "0x"):
		base, digits = 16, clean[2:]
	case t == "0":
		return 0, true
	case strings.has_prefix(t, "0"):
		base, digits = 8, clean[1:]
	case strings.contains_rune(t, ':'):
		// Sexagesimal: 1:30 == 90.
		if t[0] < '1' || t[0] > '9' do return 0, false
		total: i64 = 0
		for part in strings.split(clean, ":", context.temp_allocator) {
			v, ok := strconv.parse_i64_of_base(part, 10)
			if !ok do return 0, false
			total = total * 60 + v
		}
		return -total if neg else total, true
	case:
		if t[0] < '1' || t[0] > '9' do return 0, false
	}
	if digits == "" do return 0, false
	for c in transmute([]byte)digits {
		ok := false
		switch base {
		case 2:
			ok = c == '0' || c == '1'
		case 8:
			ok = c >= '0' && c <= '7'
		case 10:
			ok = c >= '0' && c <= '9'
		case 16:
			ok = (c >= '0' && c <= '9') || (c >= 'a' && c <= 'f') || (c >= 'A' && c <= 'F')
		}
		if !ok do return 0, false
	}
	v, ok := strconv.parse_i64_of_base(digits, base)
	if !ok do return 0, false
	return -v if neg else v, true
}

@(private = "file")
yaml_float :: proc(s: string) -> (f64, bool) {
	switch s {
	case ".inf", ".Inf", ".INF", "+.inf", "+.Inf", "+.INF":
		return math.inf_f64(1), true
	case "-.inf", "-.Inf", "-.INF":
		return math.inf_f64(-1), true
	case ".nan", ".NaN", ".NAN":
		return math.nan_f64(), true
	}
	t := s
	if strings.has_prefix(t, "-") || strings.has_prefix(t, "+") do t = t[1:]
	// [0-9][0-9_]*\.[0-9_]*([eE][-+][0-9]+)?  |  \.[0-9][0-9_]*([eE][-+][0-9]+)?
	dot := strings.index_byte(t, '.')
	if dot < 0 do return 0, false
	head, tail := t[:dot], t[dot + 1:]
	if head == "" {
		if s != t do return 0, false // `-.5` is not a float in YAML 1.1
		if tail == "" || tail[0] < '0' || tail[0] > '9' do return 0, false
	} else {
		if head[0] < '0' || head[0] > '9' do return 0, false
		for c in transmute([]byte)head do if !((c >= '0' && c <= '9') || c == '_') do return 0, false
	}
	frac, exp := tail, ""
	if e := strings.index_any(tail, "eE"); e >= 0 do frac, exp = tail[:e], tail[e + 1:]
	for c in transmute([]byte)frac do if !((c >= '0' && c <= '9') || c == '_') do return 0, false
	if exp != "" {
		if exp[0] != '-' && exp[0] != '+' do return 0, false
		if len(exp) < 2 do return 0, false
		for c in transmute([]byte)exp[1:] do if c < '0' || c > '9' do return 0, false
	}
	clean, _ := strings.remove_all(s, "_", context.temp_allocator)
	f, ok := strconv.parse_f64(clean)
	return f, ok
}

@(private = "file")
is_timestamp :: proc(s: string) -> bool {
	digit :: proc(c: byte) -> bool {return c >= '0' && c <= '9'}
	if len(s) < 8 || !digit(s[0]) || !digit(s[1]) || !digit(s[2]) || !digit(s[3]) || s[4] != '-' do return false
	if len(s) == 10 && digit(s[5]) && digit(s[6]) && s[7] == '-' && digit(s[8]) && digit(s[9]) do return true
	// YYYY-M?M-D?D(T| +)H?H:MM:SS(.frac)?( *(Z|[-+]H?H(:MM)?))?
	i := 5
	n := 0
	for i < len(s) && digit(s[i]) && n < 2 {i += 1;n += 1}
	if n == 0 || i >= len(s) || s[i] != '-' do return false
	i += 1
	n = 0
	for i < len(s) && digit(s[i]) && n < 2 {i += 1;n += 1}
	if n == 0 || i >= len(s) do return false
	if s[i] == 'T' || s[i] == 't' {
		i += 1
	} else if s[i] == ' ' || s[i] == '\t' {
		for i < len(s) && (s[i] == ' ' || s[i] == '\t') do i += 1
	} else {
		return false
	}
	n = 0
	for i < len(s) && digit(s[i]) && n < 2 {i += 1;n += 1}
	if n == 0 || i + 6 > len(s) || s[i] != ':' || !digit(s[i + 1]) || !digit(s[i + 2]) || s[i + 3] != ':' || !digit(s[i + 4]) || !digit(s[i + 5]) do return false
	i += 6
	if i < len(s) && s[i] == '.' {
		i += 1
		for i < len(s) && digit(s[i]) do i += 1
	}
	for i < len(s) && (s[i] == ' ' || s[i] == '\t') do i += 1
	if i == len(s) do return true
	if s[i] == 'Z' do return i + 1 == len(s)
	if s[i] != '-' && s[i] != '+' do return false
	i += 1
	n = 0
	for i < len(s) && digit(s[i]) && n < 2 {i += 1;n += 1}
	if n == 0 do return false
	if i == len(s) do return true
	return i + 3 == len(s) && s[i] == ':' && digit(s[i + 1]) && digit(s[i + 2])
}

// ---------- writer ----------

// `yaml.safe_dump({key: value}, sort_keys=False, default_flow_style=False,
// allow_unicode=True, width=100000)`.
yaml_dump_section :: proc(key: string, value: Value) -> string {
	m := new_map()
	map_set(m, key, value)
	b := strings.builder_make()
	dump_mapping(&b, m, 0)
	return strings.to_string(b)
}

yaml_dump :: proc(m: ^Map) -> string {
	b := strings.builder_make()
	dump_mapping(&b, m, 0)
	return strings.to_string(b)
}

@(private = "file")
pad :: proc(b: ^strings.Builder, n: int) {
	for _ in 0 ..< n do strings.write_byte(b, ' ')
}

// A mapping whose first key is written at the current column; the other keys
// are written at `indent`.
@(private = "file")
dump_mapping :: proc(b: ^strings.Builder, m: ^Map, indent: int, first_inline := false) {
	for k, i in m.keys {
		if i > 0 || !first_inline do pad(b, indent)
		strings.write_string(b, scalar_text(k, indent, true))
		strings.write_byte(b, ':')
		v := m.values[i]
		#partial switch x in v {
		case List:
			if len(x) == 0 {
				strings.write_string(b, " []\n")
			} else {
				strings.write_byte(b, '\n')
				dump_list(b, x, indent)
			}
		case ^Map:
			if x == nil || len(x.keys) == 0 {
				strings.write_string(b, " {}\n")
			} else {
				strings.write_byte(b, '\n')
				dump_mapping(b, x, indent + 2)
			}
		case:
			strings.write_byte(b, ' ')
			strings.write_string(b, scalar_value(v, indent + 2))
			strings.write_byte(b, '\n')
		}
	}
}

// A block sequence; under a mapping key PyYAML does not indent it.
@(private = "file")
dump_list :: proc(b: ^strings.Builder, l: List, indent: int) {
	for item in l {
		pad(b, indent)
		strings.write_string(b, "- ")
		#partial switch x in item {
		case ^Map:
			if x == nil || len(x.keys) == 0 do strings.write_string(b, "{}\n")
			else do dump_mapping(b, x, indent + 2, true)
		case List:
			if len(x) == 0 {
				strings.write_string(b, "[]\n")
			} else {
				// `- - x`: the inner list continues on the same line.
				inner := strings.builder_make()
				dump_list(&inner, x, indent + 2)
				strings.write_string(b, strings.trim_left(strings.to_string(inner), " "))
			}
		case:
			strings.write_string(b, scalar_value(item, indent + 2))
			strings.write_byte(b, '\n')
		}
	}
}

@(private = "file")
scalar_value :: proc(v: Value, indent: int) -> string {
	#partial switch x in v {
	case Null:
		return "null"
	case bool:
		return "true" if x else "false"
	case i64:
		return fmt.aprintf("%d", x)
	case f64:
		r := py_float_repr(x)
		if !strings.contains_rune(r, '.') && strings.contains_rune(r, 'e') {
			e := strings.index_byte(r, 'e')
			r = fmt.aprintf("%s.0%s", r[:e], r[e:])
		}
		switch r {
		case "inf":
			return ".inf"
		case "-inf":
			return "-.inf"
		case "nan":
			return ".nan"
		}
		return r
	case string:
		return scalar_text(x, indent, false)
	}
	return "null"
}

// Port of PyYAML `Emitter.analyze_scalar` + `choose_scalar_style`.
@(private = "file")
scalar_text :: proc(s: string, indent: int, simple_key: bool) -> string {
	runes := utf8.string_to_runes(s, context.temp_allocator)
	if len(runes) == 0 do return "''"
	ws :: proc(r: rune) -> bool {return r == 0 || r == ' ' || r == '\t' || r == '\r' || r == '\n' || r == 0x85 || r == 0x2028 || r == 0x2029}
	brk :: proc(r: rune) -> bool {return r == '\n' || r == 0x85 || r == 0x2028 || r == 0x2029}
	block_ind, flow_ind, line_breaks, special := false, false, false, false
	leading_space, leading_break, trailing_space, trailing_break, break_space, space_break := false, false, false, false, false, false
	if strings.has_prefix(s, "---") || strings.has_prefix(s, "...") {
		block_ind, flow_ind = true, true
	}
	preceded := true
	followed := len(runes) == 1 || ws(runes[1])
	prev_space, prev_break := false, false
	for ch, index in runes {
		if index == 0 {
			if strings.contains_rune("#,[]{}&*!|>'\"%@`", ch) {
				flow_ind, block_ind = true, true
			}
			if ch == '?' || ch == ':' {
				flow_ind = true
				if followed do block_ind = true
			}
			if ch == '-' && followed {
				flow_ind, block_ind = true, true
			}
		} else {
			if strings.contains_rune(",?[]{}", ch) do flow_ind = true
			if ch == ':' {
				flow_ind = true
				if followed do block_ind = true
			}
			if ch == '#' && preceded {
				flow_ind, block_ind = true, true
			}
		}
		if brk(ch) do line_breaks = true
		if !(ch == '\n' || (ch >= 0x20 && ch <= 0x7e)) {
			unicode_ok := (ch == 0x85 || (ch >= 0xa0 && ch <= 0xd7ff) || (ch >= 0xe000 && ch <= 0xfffd) || (ch >= 0x10000 && ch < 0x10ffff)) && ch != 0xfeff
			if !unicode_ok do special = true
		}
		if ch == ' ' {
			if index == 0 do leading_space = true
			if index == len(runes) - 1 do trailing_space = true
			if prev_break do break_space = true
			prev_space, prev_break = true, false
		} else if brk(ch) {
			if index == 0 do leading_break = true
			if index == len(runes) - 1 do trailing_break = true
			if prev_space do space_break = true
			prev_space, prev_break = false, true
		} else {
			prev_space, prev_break = false, false
		}
		preceded = ws(ch)
		followed = index + 2 >= len(runes) || ws(runes[index + 2])
	}
	allow_plain := true
	allow_single := true
	if leading_space || leading_break || trailing_space || trailing_break do allow_plain = false
	if break_space {
		allow_plain = false
		allow_single = false
	}
	if space_break || special {
		allow_plain = false
		allow_single = false
	}
	if line_breaks || block_ind do allow_plain = false
	_ = flow_ind
	if allow_plain && !(simple_key && line_breaks) && !plain_is_not_str(s) do return s
	if allow_single && !(simple_key && line_breaks) do return single_quoted(runes, indent)
	return double_quoted(runes)
}

@(private = "file")
single_quoted :: proc(text: []rune, indent: int) -> string {
	b := strings.builder_make()
	strings.write_byte(&b, '\'')
	brk :: proc(r: rune) -> bool {return r == '\n' || r == 0x85 || r == 0x2028 || r == 0x2029}
	spaces, breaks := false, false
	start := 0
	for end := 0; end <= len(text); end += 1 {
		ch: rune = -1
		if end < len(text) do ch = text[end]
		if spaces {
			if ch != ' ' {
				for r in text[start:end] do strings.write_rune(&b, r)
				start = end
			}
		} else if breaks {
			if ch == -1 || !brk(ch) {
				if text[start] == '\n' do strings.write_byte(&b, '\n')
				for r in text[start:end] {
					if r == '\n' do strings.write_byte(&b, '\n')
					else do strings.write_rune(&b, r)
				}
				pad(&b, indent)
				start = end
			}
		} else {
			if ch == -1 || ch == ' ' || brk(ch) || ch == '\'' {
				if start < end {
					for r in text[start:end] do strings.write_rune(&b, r)
					start = end
				}
			}
		}
		if ch == '\'' {
			strings.write_string(&b, "''")
			start = end + 1
		}
		if ch != -1 {
			spaces = ch == ' '
			breaks = brk(ch)
		}
	}
	strings.write_byte(&b, '\'')
	return strings.to_string(b)
}

@(private = "file")
double_quoted :: proc(text: []rune) -> string {
	b := strings.builder_make()
	strings.write_byte(&b, '"')
	for ch in text {
		allowed := (ch >= 0x20 && ch <= 0x7e) || (ch >= 0xa0 && ch <= 0xd7ff) || (ch >= 0xe000 && ch <= 0xfffd)
		if allowed && ch != '"' && ch != '\\' && ch != 0x85 && ch != 0x2028 && ch != 0x2029 && ch != 0xfeff {
			strings.write_rune(&b, ch)
			continue
		}
		switch ch {
		case 0:
			strings.write_string(&b, `\0`)
		case 7:
			strings.write_string(&b, `\a`)
		case 8:
			strings.write_string(&b, `\b`)
		case 9:
			strings.write_string(&b, `\t`)
		case 10:
			strings.write_string(&b, `\n`)
		case 11:
			strings.write_string(&b, `\v`)
		case 12:
			strings.write_string(&b, `\f`)
		case 13:
			strings.write_string(&b, `\r`)
		case 27:
			strings.write_string(&b, `\e`)
		case '"':
			strings.write_string(&b, `\"`)
		case '\\':
			strings.write_string(&b, `\\`)
		case 0x85:
			strings.write_string(&b, `\N`)
		case 0xa0:
			strings.write_string(&b, `\_`)
		case 0x2028:
			strings.write_string(&b, `\L`)
		case 0x2029:
			strings.write_string(&b, `\P`)
		case:
			if ch <= 0xff do fmt.sbprintf(&b, "\\x%02X", ch)
			else if ch <= 0xffff do fmt.sbprintf(&b, "\\u%04X", ch)
			else do fmt.sbprintf(&b, "\\U%08X", ch)
		}
	}
	strings.write_byte(&b, '"')
	return strings.to_string(b)
}
