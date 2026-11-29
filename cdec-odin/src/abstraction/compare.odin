// Blocking, the token prefilter and the behavior comparison (`abstraction/compare.py`),
// with a port of `difflib.SequenceMatcher` (`autojunk=False`, no junk) so that the
// scores are the scores of the Python port.
package abstraction

import "core:fmt"
import "core:slice"
import "core:strconv"
import "core:strings"
import "core:unicode"
import "core:unicode/utf8"

PREFILTER :: 0.6
SIZE_RATIO :: PREFILTER / (2 - PREFILTER)
MEMBER_OVERLAP :: 0.5
OUTPUT_MATCH :: 0.5
EFFECT_MATCH :: 0.7

VERDICTS :: []string{"equivalent", "guard-extension", "parameterizable", "effect-mismatch", "different", "structural"}
KINDS :: []string{"function", "method", "class"}

Verdict :: struct {
	kind:  string,
	score: f64,
	notes: [dynamic]string,
}

Match :: struct {
	a, b:        ^Unit,
	token_score: f64,
	reason:      string,
	verdict:     Verdict,
}

// Python `round(x, 3)`: the correctly rounded decimal, read back.
round3 :: proc(x: f64) -> f64 {
	buf: [64]byte
	s := strconv.write_float(buf[:], x, 'f', 3, 64)
	v, _ := strconv.parse_f64(s)
	return v
}

// ---------- SequenceMatcher ----------

@(private = "file")
Block :: struct {
	i, j, k: int,
}

@(private = "file")
longest_match :: proc(a, b: []string, b2j: ^map[string][dynamic]int, alo, ahi, blo, bhi: int) -> Block {
	besti, bestj, bestsize := alo, blo, 0
	j2len: map[int]int
	defer delete(j2len)
	for i in alo ..< ahi {
		newj2len: map[int]int
		for j in b2j[a[i]] {
			if j < blo do continue
			if j >= bhi do break
			k := j2len[j - 1] + 1
			newj2len[j] = k
			if k > bestsize do besti, bestj, bestsize = i - k + 1, j - k + 1, k
		}
		delete(j2len)
		j2len = newj2len
	}
	for besti > alo && bestj > blo && a[besti - 1] == b[bestj - 1] {
		besti, bestj, bestsize = besti - 1, bestj - 1, bestsize + 1
	}
	for besti + bestsize < ahi && bestj + bestsize < bhi && a[besti + bestsize] == b[bestj + bestsize] {
		bestsize += 1
	}
	return Block{besti, bestj, bestsize}
}

// `SequenceMatcher(None, a, b, autojunk=False).ratio()`.
@(private = "file")
ratio :: proc(a, b: []string) -> f64 {
	length := len(a) + len(b)
	if length == 0 do return 1.0
	b2j: map[string][dynamic]int
	defer {
		for _, v in b2j do delete(v)
		delete(b2j)
	}
	for x, j in b {
		list := b2j[x]
		append(&list, j)
		b2j[x] = list
	}
	matches := 0
	// `get_matching_blocks`: the ranges (alo, ahi, blo, bhi) still to search.
	ranges: [dynamic][4]int
	defer delete(ranges)
	append(&ranges, [4]int{0, len(a), 0, len(b)})
	for len(ranges) > 0 {
		r := pop(&ranges)
		alo, ahi, blo, bhi := r[0], r[1], r[2], r[3]
		m := longest_match(a, b, &b2j, alo, ahi, blo, bhi)
		if m.k > 0 {
			matches += m.k
			if alo < m.i && blo < m.j do append(&ranges, [4]int{alo, m.i, blo, m.j})
			if m.i + m.k < ahi && m.j + m.k < bhi do append(&ranges, [4]int{m.i + m.k, ahi, m.j + m.k, bhi})
		}
	}
	return 2.0 * f64(matches) / f64(length)
}

@(private = "file")
quick_ratio :: proc(a, b: []string) -> f64 {
	length := len(a) + len(b)
	if length == 0 do return 1.0
	avail: map[string]int
	defer delete(avail)
	for x in b do avail[x] += 1
	matches := 0
	for x in a {
		if avail[x] > 0 {
			avail[x] -= 1
			matches += 1
		}
	}
	return 2.0 * f64(matches) / f64(length)
}

@(private = "file")
real_quick_ratio :: proc(a, b: []string) -> f64 {
	length := len(a) + len(b)
	if length == 0 do return 1.0
	return 2.0 * f64(min(len(a), len(b))) / f64(length)
}

// The similarity of two token streams (0..1). 0.0 early when a cheap upper bound
// shows that the score is below `floor`.
similarity :: proc(a, b: []string, floor := 0.0) -> f64 {
	if real_quick_ratio(a, b) < floor || quick_ratio(a, b) < floor do return 0.0
	return ratio(a, b)
}

// ---------- blocking ----------

@(private = "file")
is_word :: proc(r: rune) -> bool {return r == '_' || unicode.is_letter(r) || unicode.is_digit(r)}

// `re.sub(r"\b(?:A|B|...)\b", "T", text)` with the names in sorted order.
@(private = "file")
erase_types :: proc(names: []string, s: string) -> string {
	if len(names) == 0 do return s
	b := strings.builder_make()
	i := 0
	prev: rune = 0
	for i < len(s) {
		r, size := utf8.decode_rune_in_string(s[i:])
		if is_word(r) && !is_word(prev) {
			replaced := false
			for name in names {
				if !strings.has_prefix(s[i:], name) do continue
				end := i + len(name)
				if end < len(s) {
					nr, _ := utf8.decode_rune_in_string(s[end:])
					if is_word(nr) do continue
				}
				strings.write_string(&b, "T")
				last, _ := utf8.decode_last_rune_in_string(name)
				prev = last
				i = end
				replaced = true
				break
			}
			if replaced do continue
		}
		strings.write_rune(&b, r)
		prev = r
		i += size
	}
	return strings.to_string(b)
}

@(private = "file")
counts :: proc(xs: []string) -> map[string]int {
	out: map[string]int
	for x in xs do out[x] += 1
	return out
}

@(private = "file")
total :: proc(c: map[string]int) -> int {
	n := 0
	for _, v in c do n += v
	return n
}

@(private = "file")
signature_relation :: proc(a, b: []string) -> string {
	ca, cb := counts(a), counts(b)
	same := len(ca) == len(cb)
	if same do for k, v in ca do if cb[k] != v do same = false
	if same do return "same"
	small, large := ca, cb
	if total(cb) < total(ca) do small, large = cb, ca
	for k, v in small do if large[k] < v do return ""
	return "sub"
}

@(private = "file")
erase_all :: proc(names: []string, xs: []string) -> [dynamic]string {
	out: [dynamic]string
	for x in xs do append(&out, erase_types(names, x))
	return out
}

@(private = "file")
relation :: proc(a, b: ^Unit, names: []string) -> string {
	if a.path == b.path && (strings.has_prefix(a.qualname, strings.concatenate({b.qualname, "."})) || strings.has_prefix(b.qualname, strings.concatenate({a.qualname, "."}))) {
		return "" // One unit is nested in the other.
	}
	if a.kind == "class" {
		set_a, set_b: map[string]bool
		for x in a.params do set_a[x] = true
		for x in b.params do set_b[x] = true
		union_n, common := len(set_a), 0
		for x in set_b {
			if x in set_a {
				common += 1
			} else {
				union_n += 1
			}
		}
		return "shared-members" if union_n > 0 && f64(common) / f64(union_n) >= MEMBER_OVERLAP else ""
	}
	if a.returns == "?" {
		untyped := true
		for x in a.params do if x != "?" do untyped = false
		for x in b.params do if x != "?" do untyped = false
		if untyped do return "untyped"
	}
	if a.returns == b.returns {
		if kind := signature_relation(a.params[:], b.params[:]); kind != "" do return strings.concatenate({kind, "-signature"})
	}
	if erase_types(names, a.returns) == erase_types(names, b.returns) {
		ea, eb := erase_all(names, a.params[:]), erase_all(names, b.params[:])
		if signature_relation(ea[:], eb[:]) != "" do return "generic-signature"
	}
	return ""
}

Pair :: struct {
	a, b:   ^Unit,
	reason: string,
}

candidate_pairs :: proc(units: []^Unit, min_tokens: int) -> [dynamic]Pair {
	out: [dynamic]Pair
	names_set: map[string]bool
	for u in units {
		if u.kind != "class" do continue
		dot := strings.last_index_byte(u.qualname, '.')
		names_set[u.qualname[dot + 1:]] = true
	}
	names: [dynamic]string
	for k in names_set do append(&names, k)
	slice.sort(names[:])
	order: [dynamic]string
	buckets: map[string][dynamic]^Unit
	for u in units {
		if len(u.tokens) < min_tokens do continue
		k := erase_types(names[:], u.returns)
		if !(k in buckets) do append(&order, k)
		list := buckets[k]
		append(&list, u)
		buckets[k] = list
	}
	for k in order {
		bucket := buckets[k]
		// ponytail: inside one bucket the scan is O(n * window). Upgrade path: MinHash/LSH.
		slice.stable_sort_by(bucket[:], proc(x, y: ^Unit) -> bool {return len(x.tokens) < len(y.tokens)})
		for a, i in bucket {
			for b in bucket[i + 1:] {
				if f64(len(a.tokens)) < SIZE_RATIO * f64(len(b.tokens)) do break
				if reason := relation(a, b, names[:]); reason != "" do append(&out, Pair{a, b, reason})
			}
		}
	}
	return out
}

// ---------- the behavior ----------

@(private = "file")
flip :: proc(c: string) -> string {
	return c[4:] if strings.has_prefix(c, "not ") else strings.concatenate({"not ", c})
}

@(private = "file")
keys_of :: proc(found: []Output) -> [dynamic][dynamic]string {
	guarded: map[string]bool
	for o in found do if o.guard do for c in o.conditions do guarded[flip(c)] = true
	out: [dynamic][dynamic]string
	for o in found {
		k: [dynamic]string
		for t in o.tokens do append(&k, t)
		for c in o.conditions {
			if c in guarded do continue
			append(&k, "when")
			for part in strings.fields(c) do append(&k, part)
		}
		append(&out, k)
	}
	return out
}

@(private = "file")
Ranked :: struct {
	sim:  f64,
	i, j: int,
}

compare_behavior :: proc(a, b: ^Unit) -> Verdict {
	out_a, out_b := outputs_of(a), outputs_of(b)
	keys_a, keys_b := keys_of(out_a), keys_of(out_b)
	ranked: [dynamic]Ranked
	for x, i in out_a {
		for y, j in out_b {
			if x.kind != y.kind do continue
			floor := EFFECT_MATCH if x.kind == "effect" else OUTPUT_MATCH
			sim := similarity(keys_a[i][:], keys_b[j][:], floor)
			if sim < floor do sim = 0
			append(&ranked, Ranked{sim, i, j})
		}
	}
	slice.sort_by(ranked[:], proc(x, y: Ranked) -> bool {
		if x.sim != y.sim do return x.sim > y.sim
		if x.i != y.i do return x.i > y.i
		return x.j > y.j
	})
	pairs: [dynamic]Ranked
	for r in ranked {
		if r.sim <= 0 do continue
		free := true
		for p in pairs do if r.i == p.i || r.j == p.j do free = false
		if free do append(&pairs, r)
	}
	slice.stable_sort_by(pairs[:], proc(x, y: Ranked) -> bool {return x.i < y.i})
	extra_a, extra_b: [dynamic]int
	for i in 0 ..< len(out_a) {
		paired := false
		for p in pairs do if p.i == i do paired = true
		if !paired do append(&extra_a, i)
	}
	for j in 0 ..< len(out_b) {
		paired := false
		for p in pairs do if p.j == j do paired = true
		if !paired do append(&extra_b, j)
	}
	others_effect, others_any := false, false
	for i in extra_a do if !out_a[i].guard {
		others_any = true
		if out_a[i].kind == "effect" do others_effect = true
	}
	for j in extra_b do if !out_b[j].guard {
		others_any = true
		if out_b[j].kind == "effect" do others_effect = true
	}
	notes: [dynamic]string
	for i in extra_a do append(&notes, fmt.aprintf("a only: %s (line %d)", out_a[i].text, out_a[i].lineno))
	for j in extra_b do append(&notes, fmt.aprintf("b only: %s (line %d)", out_b[j].text, out_b[j].lineno))
	for p in pairs do if p.sim < 1.0 do append(&notes, fmt.aprintf("%s differs: line %d vs line %d (similarity %.2f)", out_a[p.i].kind, out_a[p.i].lineno, out_b[p.j].lineno, p.sim))
	effect_order: [dynamic]int
	for p in pairs do if out_a[p.i].kind == "effect" do append(&effect_order, p.j)
	in_order := slice.is_sorted(effect_order[:])
	if !in_order do append(&notes, "the side effects run in a different order")
	kind: string
	weak := false
	for p in pairs do if p.sim < 1.0 do weak = true
	switch {
	case !in_order || others_effect:
		kind = "effect-mismatch"
	case others_any:
		kind = "different"
	case weak:
		kind = "parameterizable"
	case len(extra_a) > 0 || len(extra_b) > 0:
		kind = "guard-extension"
	case:
		kind = "equivalent"
	}
	if kind == "equivalent" {
		// Normalization hides constant values. Different values are parameters to extract.
		lit_a, lit_b := literal_values(a), literal_values(b)
		only_a, only_b: [dynamic]string
		for k, v in lit_a do if v > lit_b[k] do append(&only_a, k)
		for k, v in lit_b do if v > lit_a[k] do append(&only_b, k)
		if len(only_a) > 0 || len(only_b) > 0 {
			slice.sort(only_a[:])
			slice.sort(only_b[:])
			kind = "parameterizable"
			append(&notes, strings.concatenate({"constant values differ: ", strings.join(only_a[:], ", "), " vs ", strings.join(only_b[:], ", ")}))
		}
	}
	// Unpaired guards do not count: the kind reports them.
	sum := 0
	for k in keys_a do sum += len(k)
	for k in keys_b do sum += len(k)
	for i in extra_a do if out_a[i].guard do sum -= len(keys_a[i])
	for j in extra_b do if out_b[j].guard do sum -= len(keys_b[j])
	paired := 0.0
	for p in pairs do paired += p.sim * f64(len(keys_a[p.i]) + len(keys_b[p.j]))
	score := round3(paired / f64(sum)) if sum > 0 else 1.0
	return Verdict{kind, score, notes}
}

// The pairs with a verdict score of `threshold` or more, best first.
find_matches :: proc(units: []^Unit, threshold: f64, min_tokens: int) -> [dynamic]Match {
	floor := min(PREFILTER, threshold)
	bags: map[^Unit]map[string]int
	for u in units do if len(u.tokens) >= min_tokens do bags[u] = counts(u.tokens[:])
	out: [dynamic]Match
	for pair in candidate_pairs(units, min_tokens) {
		a, b := pair.a, pair.b
		ba, bb := bags[a], bags[b]
		common := 0
		for k, v in ba do common += min(v, bb[k])
		if f64(2 * common) / f64(len(a.tokens) + len(b.tokens)) < floor do continue
		v: Verdict
		if a.kind == "class" {
			v = Verdict{"structural", round3(similarity(a.tokens[:], b.tokens[:], floor)), nil}
		} else {
			v = compare_behavior(a, b)
		}
		// The full token score is slow, so it is computed only for a pair that stage 2 reports.
		if v.score < threshold do continue
		token := similarity(a.tokens[:], b.tokens[:], floor)
		if token >= floor do append(&out, Match{a, b, round3(token), pair.reason, v})
	}
	slice.stable_sort_by(out[:], proc(x, y: Match) -> bool {
		if x.verdict.score != y.verdict.score do return x.verdict.score > y.verdict.score
		return x.token_score > y.token_score
	})
	return out
}
