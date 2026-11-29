// A minimal XML element tree with the serialisation of lxml's
// `tree.write(pretty_print=True, xml_declaration=True, encoding="UTF-8")`,
// and a reader for the documents this tool writes.
package core

import "core:fmt"
import "core:strconv"
import "core:strings"

Xml_Element :: struct {
	tag:      string,
	attrs:    Str_Map,
	children: [dynamic]^Xml_Element,
	text:     string,
}

xml_new :: proc(tag: string) -> ^Xml_Element {
	e := new(Xml_Element)
	e.tag = tag
	return e
}

xml_sub :: proc(parent: ^Xml_Element, tag: string) -> ^Xml_Element {
	e := xml_new(tag)
	append(&parent.children, e)
	return e
}

xml_set :: proc(e: ^Xml_Element, key, value: string) {
	str_map_set(&e.attrs, key, value)
}

xml_get :: proc(e: ^Xml_Element, key: string, default := "") -> string {
	v, ok := str_map_get(e.attrs, key)
	return v if ok else default
}

xml_has :: proc(e: ^Xml_Element, key: string) -> bool {
	_, ok := str_map_get(e.attrs, key)
	return ok
}

xml_find :: proc(e: ^Xml_Element, tag: string) -> ^Xml_Element {
	for c in e.children do if c.tag == tag do return c
	return nil
}

xml_find_all :: proc(e: ^Xml_Element, tag: string) -> [dynamic]^Xml_Element {
	out: [dynamic]^Xml_Element
	for c in e.children do if c.tag == tag do append(&out, c)
	return out
}

xml_serialize :: proc(root: ^Xml_Element) -> string {
	b := strings.builder_make()
	strings.write_string(&b, "<?xml version='1.0' encoding='UTF-8'?>\n")
	write_element(&b, root, 0)
	return strings.to_string(b)
}

@(private = "file")
write_element :: proc(b: ^strings.Builder, e: ^Xml_Element, level: int) {
	for _ in 0 ..< level * 2 do strings.write_byte(b, ' ')
	strings.write_byte(b, '<')
	strings.write_string(b, e.tag)
	for k, i in e.attrs.keys {
		strings.write_byte(b, ' ')
		strings.write_string(b, k)
		strings.write_string(b, "=\"")
		escape_attr(b, e.attrs.values[i])
		strings.write_byte(b, '"')
	}
	if len(e.children) == 0 && e.text == "" {
		strings.write_string(b, "/>\n")
		return
	}
	strings.write_byte(b, '>')
	escape_text(b, e.text)
	if len(e.children) > 0 {
		strings.write_byte(b, '\n')
		for c in e.children do write_element(b, c, level + 1)
		for _ in 0 ..< level * 2 do strings.write_byte(b, ' ')
	}
	strings.write_string(b, "</")
	strings.write_string(b, e.tag)
	strings.write_string(b, ">\n")
}

@(private = "file")
escape_attr :: proc(b: ^strings.Builder, s: string) {
	for i in 0 ..< len(s) {
		switch s[i] {
		case '&':
			strings.write_string(b, "&amp;")
		case '<':
			strings.write_string(b, "&lt;")
		case '>':
			strings.write_string(b, "&gt;")
		case '"':
			strings.write_string(b, "&quot;")
		case '\n':
			strings.write_string(b, "&#10;")
		case '\r':
			strings.write_string(b, "&#13;")
		case '\t':
			strings.write_string(b, "&#9;")
		case:
			strings.write_byte(b, s[i])
		}
	}
}

@(private = "file")
escape_text :: proc(b: ^strings.Builder, s: string) {
	for i in 0 ..< len(s) {
		switch s[i] {
		case '&':
			strings.write_string(b, "&amp;")
		case '<':
			strings.write_string(b, "&lt;")
		case '>':
			strings.write_string(b, "&gt;")
		case '\r':
			strings.write_string(b, "&#13;")
		case:
			strings.write_byte(b, s[i])
		}
	}
}

// Decode `&amp;` `&lt;` `&gt;` `&quot;` `&apos;` and numeric character references.
xml_unescape :: proc(s: string) -> string {
	if !strings.contains_rune(s, '&') do return s
	b := strings.builder_make()
	i := 0
	for i < len(s) {
		if s[i] != '&' {
			strings.write_byte(&b, s[i])
			i += 1
			continue
		}
		end := strings.index_byte(s[i:], ';')
		if end < 0 {
			strings.write_byte(&b, s[i])
			i += 1
			continue
		}
		ent := s[i + 1:i + end]
		switch {
		case ent == "amp":
			strings.write_byte(&b, '&')
		case ent == "lt":
			strings.write_byte(&b, '<')
		case ent == "gt":
			strings.write_byte(&b, '>')
		case ent == "quot":
			strings.write_byte(&b, '"')
		case ent == "apos":
			strings.write_byte(&b, '\'')
		case strings.has_prefix(ent, "#x") || strings.has_prefix(ent, "#X"):
			code, _ := strconv.parse_int(ent[2:], 16)
			strings.write_rune(&b, rune(code))
		case strings.has_prefix(ent, "#"):
			code, _ := strconv.parse_int(ent[1:], 10)
			strings.write_rune(&b, rune(code))
		case:
			strings.write_string(&b, s[i:i + end + 1])
		}
		i += end + 1
	}
	return strings.to_string(b)
}

// ---------- reader ----------

@(private = "file")
Reader :: struct {
	s:   string,
	i:   int,
	err: string,
}

xml_parse :: proc(text: string) -> (root: ^Xml_Element, err: string) {
	r := Reader{s = text}
	if strings.has_prefix(r.s, "\xef\xbb\xbf") do r.i = 3
	for r.err == "" {
		skip_misc(&r)
		if r.i >= len(r.s) do break
		if r.s[r.i] != '<' {
			r.err = "content outside the root element"
			break
		}
		root = read_element(&r)
		break
	}
	if root == nil && r.err == "" do r.err = "no root element"
	return root, r.err
}

// Whitespace, comments, processing instructions and a DOCTYPE.
@(private = "file")
skip_misc :: proc(r: ^Reader) {
	for r.i < len(r.s) {
		c := r.s[r.i]
		if c == ' ' || c == '\t' || c == '\n' || c == '\r' {
			r.i += 1
			continue
		}
		rest := r.s[r.i:]
		close := ""
		switch {
		case strings.has_prefix(rest, "<?"):
			close = "?>"
		case strings.has_prefix(rest, "<!--"):
			close = "-->"
		case strings.has_prefix(rest, "<!"):
			close = ">"
		}
		if close == "" do return
		end := strings.index(rest, close)
		if end < 0 {
			r.err = "unterminated markup"
			r.i = len(r.s)
			return
		}
		r.i += end + len(close)
	}
}

@(private = "file")
read_element :: proc(r: ^Reader) -> ^Xml_Element {
	r.i += 1 // '<'
	start := r.i
	for r.i < len(r.s) && !strings.contains_rune(" \t\r\n/>", rune(r.s[r.i])) do r.i += 1
	e := xml_new(r.s[start:r.i])
	for {
		for r.i < len(r.s) && strings.contains_rune(" \t\r\n", rune(r.s[r.i])) do r.i += 1
		if r.i >= len(r.s) {
			r.err = "unterminated tag"
			return e
		}
		if r.s[r.i] == '/' {
			r.i += 2 // "/>"
			return e
		}
		if r.s[r.i] == '>' {
			r.i += 1
			break
		}
		ks := r.i
		for r.i < len(r.s) && !strings.contains_rune(" \t\r\n=", rune(r.s[r.i])) do r.i += 1
		key := r.s[ks:r.i]
		for r.i < len(r.s) && strings.contains_rune(" \t\r\n=", rune(r.s[r.i])) do r.i += 1
		if r.i >= len(r.s) {
			r.err = "unterminated attribute"
			return e
		}
		q := r.s[r.i]
		end := strings.index_byte(r.s[r.i + 1:], q)
		if end < 0 {
			r.err = "unterminated attribute value"
			return e
		}
		raw := r.s[r.i + 1:r.i + 1 + end]
		// Attribute-value normalisation: a literal tab or line break is a space.
		if strings.contains_any(raw, "\t\r\n") {
			raw, _ = strings.replace_all(raw, "\r\n", " ")
			raw, _ = strings.replace_all(raw, "\n", " ")
			raw, _ = strings.replace_all(raw, "\r", " ")
			raw, _ = strings.replace_all(raw, "\t", " ")
		}
		xml_set(e, key, xml_unescape(raw))
		r.i += end + 2
	}
	text := strings.builder_make()
	got_child := false
	for r.err == "" {
		if r.i >= len(r.s) {
			r.err = fmt.aprintf("unclosed element <%s>", e.tag)
			break
		}
		rest := r.s[r.i:]
		switch {
		case strings.has_prefix(rest, "</"):
			end := strings.index_byte(rest, '>')
			if end < 0 {
				r.err = "unterminated end tag"
				break
			}
			r.i += end + 1
			e.text = strings.to_string(text)
			return e
		case strings.has_prefix(rest, "<!--"):
			end := strings.index(rest, "-->")
			r.i += end + 3 if end >= 0 else len(rest)
		case strings.has_prefix(rest, "<![CDATA["):
			end := strings.index(rest, "]]>")
			if end < 0 {
				r.err = "unterminated CDATA"
				break
			}
			if !got_child do strings.write_string(&text, rest[9:end])
			r.i += end + 3
		case strings.has_prefix(rest, "<?"):
			end := strings.index(rest, "?>")
			r.i += end + 2 if end >= 0 else len(rest)
		case strings.has_prefix(rest, "<"):
			append(&e.children, read_element(r))
			got_child = true
		case:
			end := strings.index_byte(rest, '<')
			if end < 0 do end = len(rest)
			// Only the text before the first child is the element's text;
			// lxml calls the rest the "tail" of a child.
			if !got_child {
				chunk := rest[:end]
				if strings.contains_rune(chunk, '\r') {
					chunk, _ = strings.replace_all(chunk, "\r\n", "\n")
				}
				strings.write_string(&text, xml_unescape(chunk))
			}
			r.i += end
		}
	}
	e.text = strings.to_string(text)
	return e
}
