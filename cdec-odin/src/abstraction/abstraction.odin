// The entry point of the abstraction engine (`abstraction/__init__.py`): the
// candidate pairs of a source tree as plain rows, the JSON of
// `cdec abstractions --format json` and of the engine command of the Python bridge.
package abstraction

import "core:strings"
import "cdec:core"

DEFAULT_THRESHOLD :: 0.8
DEFAULT_MIN_TOKENS :: 40

Side :: struct {
	qualname, path, kind: string,
	line:                 int,
}

Row :: struct {
	score, token_score: f64,
	verdict, reason:    string,
	notes:              [dynamic]string,
	hint:               string,
	a, b:               Side,
}

index_tree :: proc(root: string, lang: string) -> [dynamic]^Unit {
	p := profile(lang)
	out: [dynamic]^Unit
	for f in source_files(root, p) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		d := parse_doc(p, string(data), f.rel, f.mod)
		for u in index_doc(d) {
			unit := new(Unit)
			unit^ = u
			append(&out, unit)
		}
	}
	return out
}

// The candidate pairs with a score of `threshold` or more, best first.
find_candidates :: proc(root: string, lang: string, threshold: f64 = DEFAULT_THRESHOLD, min_tokens: int = DEFAULT_MIN_TOKENS) -> (rows: [dynamic]Row, err: string) {
	if !has_profile(lang) {
		return {}, strings.concatenate({"no abstraction profile for ", core.py_repr(lang), "; supported: ", strings.join(languages()[:], ", ")})
	}
	p := profile(lang)
	units := index_tree(core.absolute_path(root), lang)
	for m in find_matches(units[:], threshold, min_tokens) {
		side :: proc(u: ^Unit) -> Side {return Side{u.qualname, u.path, u.kind, u.lineno}}
		append(&rows, Row{m.verdict.score, m.token_score, m.verdict.kind, m.reason, m.verdict.notes, p.hints[m.verdict.kind], side(m.a), side(m.b)})
	}
	return rows, ""
}

rows_to_json :: proc(rows: []Row) -> core.List {
	out: core.List
	side :: proc(s: Side) -> ^core.Map {
		m := core.new_map()
		core.map_set(m, "qualname", s.qualname)
		core.map_set(m, "path", s.path)
		core.map_set(m, "line", i64(s.line))
		core.map_set(m, "kind", s.kind)
		return m
	}
	for r in rows {
		m := core.new_map()
		core.map_set(m, "score", r.score)
		core.map_set(m, "token_score", r.token_score)
		core.map_set(m, "verdict", r.verdict)
		core.map_set(m, "reason", r.reason)
		notes: core.List
		for n in r.notes do append(&notes, n)
		core.map_set(m, "notes", notes)
		core.map_set(m, "hint", r.hint)
		core.map_set(m, "a", side(r.a))
		core.map_set(m, "b", side(r.b))
		append(&out, m)
	}
	return out
}
