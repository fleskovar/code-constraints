// The language-agnostic UML model. Every parser produces a `Project` and every
// consumer (the XMI and JSON codecs, the diff, the rules) reads one.
// A port of `code_constraints/core/model.py`.
package core

import "core:crypto/hash"
import "core:fmt"
import "core:strings"

Diff_Status :: enum {
	Unchanged,
	Added,
	Removed,
	Changed,
}

DIFF_STATUS_NAMES := [Diff_Status]string {
	.Unchanged = "unchanged",
	.Added     = "added",
	.Removed   = "removed",
	.Changed   = "changed",
}

Visibility :: enum {
	Public,
	Protected,
	Private,
	Package,
}

VISIBILITY_NAMES := [Visibility]string {
	.Public    = "public",
	.Protected = "protected",
	.Private   = "private",
	.Package   = "package",
}

CLASS_KINDS :: [?]string{"class", "interface", "abstract", "enum", "struct", "record", "static"}
ACTIVITY_NODE_KINDS :: [?]string{"initial", "final", "action", "decision", "merge", "fork", "join"}

// The single source of truth for the language set (SourceLanguage in Python).
SUPPORTED_LANGUAGES := [?]string{"python", "csharp", "typescript", "svelte", "odin", "lua", "julia"}

Source_Location :: struct {
	file:       string,
	start_line: int,
	end_line:   int,
}

Layout :: struct {
	x, y, width, height: f64,
	collapsed:           bool,
}

Edge_Layout :: struct {
	waypoints: [dynamic][2]f64,
}

// An ordered string -> string mapping. Python dicts keep insertion order, and
// the XMI and JSON output follow it, so a plain Odin map does not do.
Str_Map :: struct {
	keys:   [dynamic]string,
	values: [dynamic]string,
}

str_map_get :: proc(m: Str_Map, key: string) -> (value: string, ok: bool) {
	for k, i in m.keys {
		if k == key do return m.values[i], true
	}
	return "", false
}

str_map_set :: proc(m: ^Str_Map, key, value: string) {
	for k, i in m.keys {
		if k == key {
			m.values[i] = value
			return
		}
	}
	append(&m.keys, key)
	append(&m.values, value)
}

str_map_clone :: proc(m: Str_Map) -> Str_Map {
	out: Str_Map
	for k, i in m.keys do str_map_set(&out, k, m.values[i])
	return out
}

// Dict equality: same keys and values, in any order.
str_map_eq :: proc(a, b: Str_Map) -> bool {
	if len(a.keys) != len(b.keys) do return false
	for k, i in a.keys {
		v, ok := str_map_get(b, k)
		if !ok || v != a.values[i] do return false
	}
	return true
}

// An architectural-rule tag. `args` and `kwargs` hold argument source text.
Rule_Annotation :: struct {
	name:   string,
	args:   [dynamic]string,
	kwargs: Str_Map,
}

rule_eq :: proc(a, b: Rule_Annotation) -> bool {
	if a.name != b.name || len(a.args) != len(b.args) do return false
	for x, i in a.args do if x != b.args[i] do return false
	return str_map_eq(a.kwargs, b.kwargs)
}

rules_eq :: proc(a, b: []Rule_Annotation) -> bool {
	if len(a) != len(b) do return false
	for r, i in a do if !rule_eq(r, b[i]) do return false
	return true
}

rules_contain :: proc(rules: []Rule_Annotation, r: Rule_Annotation) -> bool {
	for x in rules do if rule_eq(x, r) do return true
	return false
}

rule_clone :: proc(r: Rule_Annotation) -> Rule_Annotation {
	out := Rule_Annotation{name = r.name, kwargs = str_map_clone(r.kwargs)}
	for a in r.args do append(&out.args, a)
	return out
}

Parameter :: struct {
	name:    string,
	type:    string,
	default: Maybe(string),
}

Attribute :: struct {
	name:        string,
	type:        string,
	visibility:  Visibility,
	is_static:   bool,
	is_readonly: bool,
	default:     Maybe(string),
	description: Maybe(string),
	status:      Diff_Status,
}

Operation :: struct {
	name:        string,
	parameters:  [dynamic]Parameter,
	return_type: string,
	visibility:  Visibility,
	is_static:   bool,
	is_abstract: bool,
	description: Maybe(string),
	rules:       [dynamic]Rule_Annotation,
	status:      Diff_Status,
}

Class :: struct {
	name:           string,
	qualified_name: string,
	kind:           string,
	attributes:     [dynamic]Attribute,
	operations:     [dynamic]Operation,
	bases:          [dynamic]string,
	location:       Maybe(Source_Location),
	layout:         Maybe(Layout),
	description:    Maybe(string),
	rules:          [dynamic]Rule_Annotation,
	status:         Diff_Status,
	// Raw type names used inside method bodies. Resolved later to "uses" edges.
	dependencies:   [dynamic]string,
	// Declaration modifiers as source text (C# keywords, Python `metaclass=`).
	modifiers:      [dynamic]string,
}

Package :: struct {
	name:           string,
	qualified_name: string,
	classes:        [dynamic]^Class,
	sub_packages:   [dynamic]^Package,
	layout:         Maybe(Layout),
	description:    Maybe(string),
	status:         Diff_Status,
}

Activity_Node :: struct {
	id:     string,
	kind:   string,
	label:  string,
	layout: Maybe(Layout),
	status: Diff_Status,
}

Activity_Edge :: struct {
	source:      string,
	target:      string,
	guard:       string,
	edge_layout: Maybe(Edge_Layout),
	status:      Diff_Status,
}

Activity :: struct {
	name:        string,
	nodes:       [dynamic]Activity_Node,
	edges:       [dynamic]Activity_Edge,
	location:    Maybe(Source_Location),
	granularity: string,
	status:      Diff_Status,
}

Lifeline :: struct {
	name:       string,
	represents: string,
	column_x:   Maybe(f64),
	status:     Diff_Status,
}

Message :: struct {
	sender:    string,
	receiver:  string,
	label:     string,
	is_return: bool,
	guard:     string,
	status:    Diff_Status,
}

Fragment :: struct {
	kind:      string,
	label:     string,
	start_row: int,
	end_row:   int,
	status:    Diff_Status,
}

Sequence :: struct {
	name:      string,
	lifelines: [dynamic]Lifeline,
	messages:  [dynamic]Message,
	fragments: [dynamic]Fragment,
	location:  Maybe(Source_Location),
	status:    Diff_Status,
}

Association :: struct {
	source:              string,
	target:              string,
	name:                Maybe(string),
	source_multiplicity: Maybe(string),
	target_multiplicity: Maybe(string),
	source_role:         Maybe(string),
	target_role:         Maybe(string),
	status:              Diff_Status,
}

// What a model file is, and where it comes from (`core/provenance.py`).
Model_Info :: struct {
	kind:      string, // snapshot | design
	id:        string,
	title:     string,
	created:   string,
	author:    string,
	commit:    string,
	branch:    string,
	dirty:     bool,
	source:    string,
	rationale: string,
	based_on:  ^Model_Info,
	notes:     Str_Map,
}

Project :: struct {
	source_language: string,
	packages:        [dynamic]^Package,
	activities:      [dynamic]^Activity,
	sequences:       [dynamic]^Sequence,
	associations:    [dynamic]Association,
	root_path:       string,
	info:            ^Model_Info,
	// Cache for `build_class_index` (associations.odin).
	assoc_index:     ^map[string]string,
}

new_project :: proc(lang: string) -> ^Project {
	p := new(Project)
	p.source_language = lang
	return p
}

new_class :: proc(name, qualified_name: string, kind := "class") -> ^Class {
	c := new(Class)
	c.name = name
	c.qualified_name = qualified_name
	c.kind = kind
	return c
}

new_package :: proc(name, qualified_name: string) -> ^Package {
	p := new(Package)
	p.name = name
	p.qualified_name = qualified_name
	return p
}

is_supported_language :: proc(lang: string) -> bool {
	for l in SUPPORTED_LANGUAGES do if l == lang do return true
	return false
}

is_class_kind :: proc(kind: string) -> bool {
	for k in CLASS_KINDS do if k == kind do return true
	return false
}

parameter_signature :: proc(p: Parameter) -> string {
	return fmt.aprintf("%s:%s", p.name, p.type)
}

attribute_signature :: proc(a: Attribute) -> string {
	return fmt.aprintf("%s:%s", a.name, a.type)
}

operation_signature :: proc(op: Operation) -> string {
	b := strings.builder_make()
	strings.write_string(&b, op.name)
	strings.write_byte(&b, '(')
	for p, i in op.parameters {
		if i > 0 do strings.write_byte(&b, ',')
		strings.write_string(&b, p.name)
		strings.write_byte(&b, ':')
		strings.write_string(&b, p.type)
	}
	strings.write_string(&b, "):")
	strings.write_string(&b, op.return_type)
	return strings.to_string(b)
}

// Deterministic id for cross-revision matching: `kind-<sha1(kind|qname)[:16]>`.
stable_id :: proc(kind, qualified_name: string) -> string {
	h := sha1_hex(fmt.tprintf("%s|%s", kind, qualified_name))
	return fmt.aprintf("%s-%s", strings.to_lower(kind, context.temp_allocator), h[:16])
}

class_stable_id :: proc(c: ^Class) -> string {return stable_id("Class", c.qualified_name)}
package_stable_id :: proc(p: ^Package) -> string {return stable_id("Package", p.qualified_name)}
activity_stable_id :: proc(a: ^Activity) -> string {return stable_id("Activity", a.name)}
sequence_stable_id :: proc(s: ^Sequence) -> string {return stable_id("Sequence", s.name)}

sha1_hex :: proc(text: string, allocator := context.allocator) -> string {
	digest := hash.hash_string(.Insecure_SHA1, text, context.temp_allocator)
	return hex_lower(digest, allocator)
}

sha256_hex :: proc(text: string, allocator := context.allocator) -> string {
	digest := hash.hash_string(.SHA256, text, context.temp_allocator)
	return hex_lower(digest, allocator)
}

hex_lower :: proc(data: []byte, allocator := context.allocator) -> string {
	HEX := "0123456789abcdef"
	out := make([]byte, len(data) * 2, allocator)
	for b, i in data {
		out[2 * i] = HEX[b >> 4]
		out[2 * i + 1] = HEX[b & 0xf]
	}
	return string(out)
}

// Every package, depth first: a package, then its sub-packages.
walk_packages :: proc(packages: []^Package, out: ^[dynamic]^Package) {
	for p in packages {
		append(out, p)
		walk_packages(p.sub_packages[:], out)
	}
}

all_packages :: proc(project: ^Project) -> [dynamic]^Package {
	out: [dynamic]^Package
	walk_packages(project.packages[:], &out)
	return out
}

iter_classes :: proc(project: ^Project) -> [dynamic]^Class {
	out: [dynamic]^Class
	for p in all_packages(project) do for c in p.classes do append(&out, c)
	return out
}

count_classes :: proc(project: ^Project) -> int {
	n := 0
	for p in all_packages(project) do n += len(p.classes)
	return n
}

// A package by qualified name, created with its parents when absent. Every
// parser has the same helper; this is the one copy.
ensure_package :: proc(project: ^Project, qualified_name: string, index: ^map[string]^Package) -> ^Package {
	if p, ok := index[qualified_name]; ok do return p
	if qualified_name == "__root__" {
		p := new_package("__root__", "__root__")
		append(&project.packages, p)
		index[qualified_name] = p
		return p
	}
	cut := strings.last_index_byte(qualified_name, '.')
	p: ^Package
	if cut < 0 {
		p = new_package(qualified_name, qualified_name)
		append(&project.packages, p)
	} else {
		parent := ensure_package(project, qualified_name[:cut], index)
		p = new_package(qualified_name[cut + 1:], qualified_name)
		append(&parent.sub_packages, p)
	}
	index[qualified_name] = p
	return p
}

// `pkg.Name`, or `Name` for the implicit root package.
qualify :: proc(package_qn, name: string) -> string {
	if package_qn == "" || package_qn == "__root__" do return name
	return fmt.aprintf("%s.%s", package_qn, name)
}

// ---------- deep copies (the diff keeps both sides intact) ----------

clone_attribute :: proc(a: Attribute) -> Attribute {return a}

clone_operation :: proc(op: Operation) -> Operation {
	out := op
	out.parameters = {}
	out.rules = {}
	for p in op.parameters do append(&out.parameters, p)
	for r in op.rules do append(&out.rules, rule_clone(r))
	return out
}

clone_class :: proc(c: ^Class) -> ^Class {
	out := new(Class)
	out^ = c^
	out.attributes = {}
	out.operations = {}
	out.bases = {}
	out.rules = {}
	out.dependencies = {}
	out.modifiers = {}
	for a in c.attributes do append(&out.attributes, a)
	for op in c.operations do append(&out.operations, clone_operation(op))
	for b in c.bases do append(&out.bases, b)
	for r in c.rules do append(&out.rules, rule_clone(r))
	for d in c.dependencies do append(&out.dependencies, d)
	for m in c.modifiers do append(&out.modifiers, m)
	return out
}

clone_package :: proc(p: ^Package) -> ^Package {
	out := new(Package)
	out^ = p^
	out.classes = {}
	out.sub_packages = {}
	for c in p.classes do append(&out.classes, clone_class(c))
	for s in p.sub_packages do append(&out.sub_packages, clone_package(s))
	return out
}

clone_activity :: proc(a: ^Activity) -> ^Activity {
	out := new(Activity)
	out^ = a^
	out.nodes = {}
	out.edges = {}
	for n in a.nodes do append(&out.nodes, n)
	for e in a.edges do append(&out.edges, e)
	return out
}

clone_sequence :: proc(s: ^Sequence) -> ^Sequence {
	out := new(Sequence)
	out^ = s^
	out.lifelines = {}
	out.messages = {}
	out.fragments = {}
	for l in s.lifelines do append(&out.lifelines, l)
	for m in s.messages do append(&out.messages, m)
	for f in s.fragments do append(&out.fragments, f)
	return out
}

clone_info :: proc(info: ^Model_Info) -> ^Model_Info {
	if info == nil do return nil
	out := new(Model_Info)
	out^ = info^
	out.notes = str_map_clone(info.notes)
	out.based_on = clone_info(info.based_on)
	return out
}
