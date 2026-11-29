// A JSON / YAML document tree that keeps key order, like a Python dict.
package core

import "core:fmt"
import "core:strconv"
import "core:strings"

Null :: struct {}

Value :: union {
	Null,
	bool,
	i64,
	f64,
	string,
	List,
	^Map,
}

List :: distinct [dynamic]Value

Map :: struct {
	keys:   [dynamic]string,
	values: [dynamic]Value,
}

new_map :: proc() -> ^Map {return new(Map)}

map_set :: proc(m: ^Map, key: string, value: Value) {
	for k, i in m.keys {
		if k == key {
			m.values[i] = value
			return
		}
	}
	append(&m.keys, key)
	append(&m.values, value)
}

map_get :: proc(m: ^Map, key: string) -> (Value, bool) {
	if m == nil do return nil, false
	for k, i in m.keys do if k == key do return m.values[i], true
	return nil, false
}

map_has :: proc(m: ^Map, key: string) -> bool {
	_, ok := map_get(m, key)
	return ok
}

map_delete :: proc(m: ^Map, key: string) {
	for k, i in m.keys {
		if k == key {
			ordered_remove(&m.keys, i)
			ordered_remove(&m.values, i)
			return
		}
	}
}

as_map :: proc(v: Value) -> ^Map {
	m, _ := v.(^Map)
	return m
}

as_list :: proc(v: Value) -> (List, bool) {
	l, ok := v.(List)
	return l, ok
}

is_null :: proc(v: Value) -> bool {
	if v == nil do return true
	_, ok := v.(Null)
	return ok
}

// Python truthiness: None, False, 0, "", [] and {} are false.
truthy :: proc(v: Value) -> bool {
	switch x in v {
	case Null:
		return false
	case bool:
		return x
	case i64:
		return x != 0
	case f64:
		return x != 0
	case string:
		return x != ""
	case List:
		return len(x) > 0
	case ^Map:
		return x != nil && len(x.keys) > 0
	}
	return false
}

// Python `str(value)`.
value_str :: proc(v: Value) -> string {
	switch x in v {
	case Null:
		return "None"
	case bool:
		return "True" if x else "False"
	case i64:
		return fmt.aprintf("%d", x)
	case f64:
		return py_float_repr(x)
	case string:
		return x
	case List, ^Map:
		return json_dumps(v, -1)
	}
	return "None"
}

// `str(raw.get(key) or "")`: the text of a value, "" for a false one.
get_str :: proc(m: ^Map, key: string, default := "") -> string {
	v, ok := map_get(m, key)
	if !ok || !truthy(v) do return default
	return value_str(v)
}

// `raw.get(key, default)` for a value that must stay a string when present
// (an empty string is kept).
get_str_keep :: proc(m: ^Map, key: string, default := "") -> string {
	v, ok := map_get(m, key)
	if !ok || is_null(v) do return default
	return value_str(v)
}

get_bool :: proc(m: ^Map, key: string) -> bool {
	v, _ := map_get(m, key)
	return truthy(v)
}

// A list of strings (`list(raw.get(key) or [])`).
get_str_list :: proc(m: ^Map, key: string) -> [dynamic]string {
	out: [dynamic]string
	v, _ := map_get(m, key)
	if l, ok := v.(List); ok {
		for item in l do append(&out, value_str(item))
	}
	return out
}

value_list_of_str :: proc(v: Value) -> [dynamic]string {
	out: [dynamic]string
	#partial switch x in v {
	case List:
		for item in x do append(&out, value_str(item))
	case string:
		append(&out, x)
	}
	return out
}

// Python `repr(float)`: the shortest text that reads back as the same value.
py_float_repr :: proc(f: f64) -> string {
	if f != f do return "nan"
	if f > 1.7976931348623157e308 do return "inf"
	if f < -1.7976931348623157e308 do return "-inf"
	buf: [64]byte
	s := strconv.write_float(buf[:], f, 'g', -1, 64)
	if len(s) > 0 && s[0] == '+' do s = s[1:]
	// Python uses exponent notation outside 1e-4 <= |f| < 1e16.
	mant, exp_part := s, ""
	if e := strings.index_byte(s, 'e'); e >= 0 {
		mant, exp_part = s[:e], s[e + 1:]
	}
	if exp_part == "" {
		if !strings.contains_any(mant, ".") do return fmt.aprintf("%s.0", mant)
		return strings.clone(mant)
	}
	exp, _ := strconv.parse_int(exp_part)
	if exp >= -4 && exp < 16 {
		// Expand: the digits of `mant` shifted by `exp`.
		neg := strings.has_prefix(mant, "-")
		digits, _ := strings.remove_all(strings.trim_prefix(mant, "-"), ".", context.temp_allocator)
		point := 1 + int(exp)
		b := strings.builder_make()
		if neg do strings.write_byte(&b, '-')
		if point <= 0 {
			strings.write_string(&b, "0.")
			for _ in 0 ..< -point do strings.write_byte(&b, '0')
			strings.write_string(&b, digits)
		} else if point >= len(digits) {
			strings.write_string(&b, digits)
			for _ in 0 ..< point - len(digits) do strings.write_byte(&b, '0')
			strings.write_string(&b, ".0")
		} else {
			strings.write_string(&b, digits[:point])
			strings.write_byte(&b, '.')
			strings.write_string(&b, digits[point:])
		}
		return strings.to_string(b)
	}
	sign := "+" if exp >= 0 else "-"
	return fmt.aprintf("%se%s%02d", mant, sign, abs(exp))
}

// ---------- JSON ----------

// `json.dumps(v, indent=indent, ensure_ascii=True)`. A negative indent is the
// compact form `json.dumps(v)` (", " and ": " separators).
json_dumps :: proc(v: Value, indent := 2) -> string {
	b := strings.builder_make()
	json_write(&b, v, indent, 0)
	return strings.to_string(b)
}

@(private)
json_write :: proc(b: ^strings.Builder, v: Value, indent, level: int) {
	newline :: proc(b: ^strings.Builder, indent, level: int) {
		strings.write_byte(b, '\n')
		for _ in 0 ..< indent * level do strings.write_byte(b, ' ')
	}
	switch x in v {
	case Null:
		strings.write_string(b, "null")
	case bool:
		strings.write_string(b, "true" if x else "false")
	case i64:
		fmt.sbprintf(b, "%d", x)
	case f64:
		strings.write_string(b, py_float_repr(x))
	case string:
		json_write_string(b, x)
	case List:
		if len(x) == 0 {
			strings.write_string(b, "[]")
			return
		}
		strings.write_byte(b, '[')
		for item, i in x {
			if i > 0 do strings.write_string(b, "," if indent >= 0 else ", ")
			if indent >= 0 do newline(b, indent, level + 1)
			json_write(b, item, indent, level + 1)
		}
		if indent >= 0 do newline(b, indent, level)
		strings.write_byte(b, ']')
	case ^Map:
		if x == nil || len(x.keys) == 0 {
			strings.write_string(b, "{}")
			return
		}
		strings.write_byte(b, '{')
		for k, i in x.keys {
			if i > 0 do strings.write_string(b, "," if indent >= 0 else ", ")
			if indent >= 0 do newline(b, indent, level + 1)
			json_write_string(b, k)
			strings.write_string(b, ": ")
			json_write(b, x.values[i], indent, level + 1)
		}
		if indent >= 0 do newline(b, indent, level)
		strings.write_byte(b, '}')
	case:
		strings.write_string(b, "null")
	}
}

json_write_string :: proc(b: ^strings.Builder, s: string) {
	strings.write_byte(b, '"')
	for r in s {
		switch r {
		case '"':
			strings.write_string(b, `\"`)
		case '\\':
			strings.write_string(b, `\\`)
		case '\n':
			strings.write_string(b, `\n`)
		case '\r':
			strings.write_string(b, `\r`)
		case '\t':
			strings.write_string(b, `\t`)
		case '\b':
			strings.write_string(b, `\b`)
		case '\f':
			strings.write_string(b, `\f`)
		case:
			if r >= 0x20 && r <= 0x7e {
				strings.write_rune(b, r)
			} else if r < 0x10000 {
				fmt.sbprintf(b, "\\u%04x", r)
			} else {
				v := r - 0x10000
				fmt.sbprintf(b, "\\u%04x\\u%04x", 0xd800 + (v >> 10), 0xdc00 + (v & 0x3ff))
			}
		}
	}
	strings.write_byte(b, '"')
}

Json_Parser :: struct {
	s:   string,
	i:   int,
	err: string,
}

json_parse :: proc(text: string) -> (v: Value, err: string) {
	p := Json_Parser{s = text}
	json_ws(&p)
	v = json_value(&p)
	json_ws(&p)
	if p.err == "" && p.i < len(p.s) do p.err = fmt.aprintf("extra data at offset %d", p.i)
	return v, p.err
}

@(private)
json_ws :: proc(p: ^Json_Parser) {
	for p.i < len(p.s) {
		switch p.s[p.i] {
		case ' ', '\t', '\n', '\r':
			p.i += 1
		case:
			return
		}
	}
}

@(private)
json_fail :: proc(p: ^Json_Parser, what: string) -> Value {
	if p.err == "" do p.err = fmt.aprintf("%s at offset %d", what, p.i)
	return Null{}
}

@(private)
json_value :: proc(p: ^Json_Parser) -> Value {
	if p.err != "" do return Null{}
	if p.i >= len(p.s) do return json_fail(p, "unexpected end of JSON")
	switch p.s[p.i] {
	case '{':
		p.i += 1
		m := new_map()
		json_ws(p)
		if p.i < len(p.s) && p.s[p.i] == '}' {
			p.i += 1
			return m
		}
		for {
			json_ws(p)
			if p.i >= len(p.s) || p.s[p.i] != '"' do return json_fail(p, "expected a property name")
			key := json_string(p)
			json_ws(p)
			if p.i >= len(p.s) || p.s[p.i] != ':' do return json_fail(p, "expected ':'")
			p.i += 1
			json_ws(p)
			map_set(m, key, json_value(p))
			if p.err != "" do return Null{}
			json_ws(p)
			if p.i < len(p.s) && p.s[p.i] == ',' {
				p.i += 1
				continue
			}
			if p.i < len(p.s) && p.s[p.i] == '}' {
				p.i += 1
				return m
			}
			return json_fail(p, "expected ',' or '}'")
		}
	case '[':
		p.i += 1
		l: List
		json_ws(p)
		if p.i < len(p.s) && p.s[p.i] == ']' {
			p.i += 1
			return l
		}
		for {
			json_ws(p)
			append(&l, json_value(p))
			if p.err != "" do return Null{}
			json_ws(p)
			if p.i < len(p.s) && p.s[p.i] == ',' {
				p.i += 1
				continue
			}
			if p.i < len(p.s) && p.s[p.i] == ']' {
				p.i += 1
				return l
			}
			return json_fail(p, "expected ',' or ']'")
		}
	case '"':
		return json_string(p)
	case 't':
		if strings.has_prefix(p.s[p.i:], "true") {
			p.i += 4
			return true
		}
	case 'f':
		if strings.has_prefix(p.s[p.i:], "false") {
			p.i += 5
			return false
		}
	case 'n':
		if strings.has_prefix(p.s[p.i:], "null") {
			p.i += 4
			return Null{}
		}
	case '-', '0' ..= '9':
		start := p.i
		is_float := false
		for p.i < len(p.s) {
			c := p.s[p.i]
			if c == '.' || c == 'e' || c == 'E' do is_float = true
			if !(c == '-' || c == '+' || c == '.' || c == 'e' || c == 'E' || (c >= '0' && c <= '9')) do break
			p.i += 1
		}
		text := p.s[start:p.i]
		if is_float {
			f, ok := strconv.parse_f64(text)
			if !ok do return json_fail(p, "bad number")
			return f
		}
		n, ok := strconv.parse_i64(text)
		if !ok do return json_fail(p, "bad number")
		return n
	}
	return json_fail(p, "unexpected character")
}

@(private)
json_string :: proc(p: ^Json_Parser) -> string {
	p.i += 1 // opening quote
	b := strings.builder_make()
	for p.i < len(p.s) {
		c := p.s[p.i]
		if c == '"' {
			p.i += 1
			return strings.to_string(b)
		}
		if c != '\\' {
			strings.write_byte(&b, c)
			p.i += 1
			continue
		}
		if p.i + 1 >= len(p.s) do break
		e := p.s[p.i + 1]
		p.i += 2
		switch e {
		case 'n':
			strings.write_byte(&b, '\n')
		case 't':
			strings.write_byte(&b, '\t')
		case 'r':
			strings.write_byte(&b, '\r')
		case 'b':
			strings.write_byte(&b, '\b')
		case 'f':
			strings.write_byte(&b, '\f')
		case 'u':
			if p.i + 4 > len(p.s) do break
			code, _ := strconv.parse_int(p.s[p.i:p.i + 4], 16)
			p.i += 4
			r := rune(code)
			if r >= 0xd800 && r < 0xdc00 && p.i + 6 <= len(p.s) && p.s[p.i] == '\\' && p.s[p.i + 1] == 'u' {
				low, _ := strconv.parse_int(p.s[p.i + 2:p.i + 6], 16)
				if low >= 0xdc00 && low < 0xe000 {
					r = 0x10000 + ((r - 0xd800) << 10) + (rune(low) - 0xdc00)
					p.i += 6
				}
			}
			strings.write_rune(&b, r)
		case:
			strings.write_byte(&b, e)
		}
	}
	json_fail(p, "unterminated string")
	return ""
}
