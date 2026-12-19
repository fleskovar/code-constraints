// Python support (`python/parser.py`, `python/rules_extract.py`).
//
// Packages mirror the folders. Classes and their methods come from the class
// definitions at module level. Instance attributes come from `self.x = ...`
// in `__init__`. Tags count only when imported from the shim module.
package lang_python

import "core:fmt"
import "core:strings"
import "cdec:core"
import ts_python "deps:odin-tree-sitter/parsers/python"

SKIP_DIRS :: []string{"__pycache__", ".venv", "venv", ".tox", "build", "dist", ".git"}

File :: struct {
	rel:     string,
	mod:     string,
	parsed:  core.Parsed,
	imports: Import_Map,
	origins: core.Str_Map,
}

parse_file :: proc(source: string) -> core.Parsed {
	return core.parse_with(ts_python.tree_sitter_python(), source)
}

read_files :: proc(root: string, skip := true) -> [dynamic]File {
	out: [dynamic]File
	skip_dirs := SKIP_DIRS if skip else nil
	for f in core.walk_source_files(root, {".py"}, skip_dirs) {
		data, ok := core.read_bytes(f.abs)
		if !ok do continue
		p := parse_file(string(data))
		append(&out, File{rel = f.rel, mod = f.mod, parsed = p, imports = build_import_map(p.root, p.source), origins = import_origins(p.root, p.source)})
	}
	return out
}

// ---------- rule tags ----------

Import_Map :: struct {
	// local name -> exported shim name, for `from <shim> import x [as y]`
	from_imports:   core.Str_Map,
	// local module alias -> shim module
	module_aliases: core.Str_Map,
}

// Every import statement of the file, nested ones included (`ast.walk`).
@(private)
import_nodes :: proc(root: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for a in ast_walk(Ast{node = root}) {
		if t := type_of(a.node); a.kind == .Node && (t == "import_from_statement" || t == "import_statement") do append(&out, a.node)
	}
	return out
}

// (name, alias) pairs of an import statement.
@(private)
import_names :: proc(n: Node, src: string) -> [dynamic][2]string {
	out: [dynamic][2]string
	for c, i in core.children(n) {
		if core.child_field_name(n, i) != "name" do continue
		if type_of(c) == "aliased_import" {
			append(&out, [2]string{text(core.field(c, "name"), src), text(core.field(c, "alias"), src)})
		} else {
			append(&out, [2]string{text(c, src), ""})
		}
	}
	// `from x import *`
	if len(out) == 0 && core.has_child_type(n, "wildcard_import") do append(&out, [2]string{"*", ""})
	return out
}

// The module of `from M import ...`, and whether it is relative.
@(private)
from_module :: proc(n: Node, src: string) -> (module: string, relative: bool) {
	m := core.field(n, "module_name")
	if core.node_is_null(m) do return "", false
	if type_of(m) == "relative_import" {
		for c in core.named_children(m) do if type_of(c) == "dotted_name" do return text(c, src), true
		return "", true
	}
	return text(m, src), false
}

build_import_map :: proc(root: Node, src: string) -> Import_Map {
	im: Import_Map
	for m in core.PYTHON_SHIM_MODULES do core.str_map_set(&im.module_aliases, m, m)
	for n in import_nodes(root) {
		if type_of(n) == "import_from_statement" {
			mod, _ := from_module(n, src)
			if core.contains_str(core.PYTHON_SHIM_MODULES[:], mod) {
				for pair in import_names(n, src) do core.str_map_set(&im.from_imports, pair[1] if pair[1] != "" else pair[0], pair[0])
			} else if mod == "code_constraints" {
				for pair in import_names(n, src) {
					if pair[0] == "rules" do core.str_map_set(&im.module_aliases, pair[1] if pair[1] != "" else "rules", "code_constraints.rules")
				}
			}
		} else {
			for pair in import_names(n, src) {
				if core.contains_str(core.PYTHON_SHIM_MODULES[:], pair[0]) && pair[1] != "" do core.str_map_set(&im.module_aliases, pair[1], pair[0])
			}
		}
	}
	return im
}

// Local name -> the dotted name that the file imports under it.
import_origins :: proc(root: Node, src: string) -> core.Str_Map {
	out: core.Str_Map
	for n in import_nodes(root) {
		if type_of(n) == "import_from_statement" {
			mod, relative := from_module(n, src)
			if mod == "" || relative do continue
			for pair in import_names(n, src) do core.str_map_set(&out, pair[1] if pair[1] != "" else pair[0], fmt.aprintf("%s.%s", mod, pair[0]))
		} else {
			for pair in import_names(n, src) do if pair[1] != "" do core.str_map_set(&out, pair[1], pair[0])
		}
	}
	return out
}

// The decorator expressions of a definition (its `decorated_definition`).
decorators :: proc(def: Node) -> [dynamic]Node {
	out: [dynamic]Node
	parent := core.node_parent(def)
	if core.node_is_null(parent) || type_of(parent) != "decorated_definition" do return out
	for c in core.named_children(parent) {
		if type_of(c) == "decorator" && core.named_child_count(c) > 0 do append(&out, unwrap(core.named_child(c, 0)))
	}
	return out
}

// The catalog id a decorator names, honouring the import gate.
@(private)
decorator_spec :: proc(dec: Node, src: string, im: ^Import_Map) -> ^core.Rule_Spec {
	callee := core.field(dec, "function") if type_of(dec) == "call" else dec
	t := unparse(callee, src)
	if t == "" do return nil
	if !strings.contains_rune(t, '.') {
		exported, ok := core.str_map_get(im.from_imports, t)
		return core.spec_by_python_name(exported) if ok else nil
	}
	dot := strings.last_index_byte(t, '.')
	if _, ok := core.str_map_get(im.module_aliases, t[:dot]); ok do return core.spec_by_python_name(t[dot + 1:])
	return nil
}

extract_rules :: proc(decs: []Node, src: string, im: ^Import_Map) -> [dynamic]core.Rule_Annotation {
	out: [dynamic]core.Rule_Annotation
	for dec in decs {
		spec := decorator_spec(dec, src, im)
		if spec == nil do continue
		r := core.Rule_Annotation{name = spec.id}
		if type_of(dec) == "call" {
			args := core.field(dec, "arguments")
			for a in core.named_children(args) {
				switch type_of(a) {
				case "keyword_argument":
					core.str_map_set(&r.kwargs, text(core.field(a, "name"), src), unparse(core.field(a, "value"), src))
				case "comment", "dictionary_splat":
				case:
					append(&r.args, unparse(a, src))
				}
			}
		}
		append(&out, r)
	}
	return out
}

is_lock_decorator :: proc(dec: Node, src: string, im: ^Import_Map) -> bool {
	spec := decorator_spec(dec, src, im)
	return spec != nil && spec.id == core.LOCK_RULE
}

// ---------- parser ----------

// A class/function definition at the top of a block: (definition, wrapper).
definitions :: proc(block: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for c in core.named_children(block) {
		switch type_of(c) {
		case "class_definition", "function_definition":
			append(&out, c)
		case "decorated_definition":
			def := core.field(c, "definition")
			if !core.node_is_null(def) do append(&out, def)
		}
	}
	return out
}

// The line where the AST node ends: its last token that is not a comment.
end_line :: proc(n: Node) -> int {
	cur := n
	for {
		kids := core.children(cur)
		last := -1
		for i := len(kids) - 1; i >= 0; i -= 1 {
			t := type_of(kids[i])
			if t == "comment" || core.end_byte(kids[i]) == core.start_byte(kids[i]) do continue
			last = i
			break
		}
		if last < 0 do return core.end_line(cur)
		cur = kids[last]
	}
}

// `ast.get_docstring(node, clean=True)` of a class, a function or a module.
docstring :: proc(body: Node, src: string) -> Maybe(string) {
	if core.node_is_null(body) do return nil
	for c in core.named_children(body) {
		if type_of(c) == "comment" do continue
		if type_of(c) != "expression_statement" || core.named_child_count(c) != 1 do return nil
		s := core.named_child(c, 0)
		v, ok := string_value(s, src)
		if !ok || is_bytes_string(s, src) do return nil
		d := core.py_cleandoc(v)
		if d == "" do return nil
		return d
	}
	return nil
}

@(private)
is_bytes_string :: proc(n: Node, src: string) -> bool {
	t := text(n, src)
	for i in 0 ..< len(t) {
		switch t[i] {
		case 'b', 'B':
			return true
		case '"', '\'':
			return false
		}
	}
	return false
}

parse_project :: proc(root: string) -> (^core.Project, string) {
	if !core.is_dir(root) do return nil, fmt.aprintf("not a directory: %s", core.absolute_path(root))
	project := core.new_project("python")
	project.root_path = core.absolute_path(root)
	index: map[string]^core.Package
	for &f in read_files(project.root_path) {
		pkg_qn := core.package_from_rel(f.mod)
		pkg := core.ensure_package(project, pkg_qn, &index)
		src := f.parsed.source
		for def in definitions(f.parsed.root) {
			if type_of(def) == "class_definition" do append(&pkg.classes, class_from_node(def, pkg_qn, f.rel, src, &f.imports, &f.origins))
		}
		for tag in core.find_tags(src, "#") {
			if tag.self_closed do continue
			if tag.kind == "uml-activity" {
				if act := build_activity(tag, f.parsed.root, src, f.rel); act != nil do append(&project.activities, act)
			} else if tag.kind == "uml-sequence" {
				if seq := build_sequence(tag, f.parsed.root, src, f.rel); seq != nil do append(&project.sequences, seq)
			}
		}
	}
	return project, ""
}

KIND_OF_BASE :: [][2]string {
	{"abc.ABC", "abstract"},
	{"typing.Protocol", "interface"},
	{"typing_extensions.Protocol", "interface"},
	{"enum.Enum", "enum"},
	{"enum.IntEnum", "enum"},
	{"enum.StrEnum", "enum"},
	{"enum.Flag", "enum"},
	{"enum.IntFlag", "enum"},
	{"enum.ReprEnum", "enum"},
	{"typing.NamedTuple", "record"},
	{"typing.TypedDict", "record"},
	{"typing_extensions.NamedTuple", "record"},
	{"typing_extensions.TypedDict", "record"},
	{"pydantic.BaseModel", "record"},
	{"msgspec.Struct", "record"},
}

RECORD_DECORATORS :: []string{"dataclasses.dataclass", "pydantic.dataclasses.dataclass", "attr.s", "attr.attrs", "attr.define", "attr.frozen", "attr.mutable", "attr.dataclass", "attrs.s", "attrs.attrs", "attrs.define", "attrs.frozen", "attrs.mutable", "attrs.dataclass"}

// The dotted name `expr` refers to, without a call or a subscript.
@(private)
qualified :: proc(expr: Node, src: string, origins: ^core.Str_Map) -> string {
	e := unwrap(expr)
	for {
		if type_of(e) == "call" do e = unwrap(core.field(e, "function"))
		else if type_of(e) == "subscript" do e = unwrap(core.field(e, "value"))
		else do break
	}
	t := unparse(e, src)
	head, rest := t, ""
	if dot := strings.index_byte(t, '.'); dot >= 0 do head, rest = t[:dot], t[dot:]
	if o, ok := core.str_map_get(origins^, head); ok do head = o
	return strings.concatenate({head, rest})
}

@(private)
class_kind :: proc(bases_, keywords: []Node, decs: []Node, src: string, origins: ^core.Str_Map) -> string {
	for b in bases_ {
		q := qualified(b, src, origins)
		for pair in KIND_OF_BASE do if pair[0] == q do return pair[1]
	}
	for kw in keywords {
		if text(core.field(kw, "name"), src) == "metaclass" && qualified(core.field(kw, "value"), src, origins) == "abc.ABCMeta" do return "abstract"
	}
	for d in decs do if core.contains_str(RECORD_DECORATORS, qualified(d, src, origins)) do return "record"
	return "class"
}

@(private)
class_from_node :: proc(node: Node, package_qn, file, src: string, im: ^Import_Map, origins: ^core.Str_Map) -> ^core.Class {
	name := text(core.field(node, "name"), src)
	positional, keywords: [dynamic]Node
	if args := core.field(node, "superclasses"); !core.node_is_null(args) {
		for c in core.named_children(args) {
			switch type_of(c) {
			case "keyword_argument":
				append(&keywords, c)
			case "comment", "list_splat", "dictionary_splat":
			case:
				append(&positional, c)
			}
		}
	}
	decs := decorators(node)
	cls := core.new_class(name, core.qualify(package_qn, name), class_kind(positional[:], keywords[:], decs[:], src, origins))
	for b in positional do append(&cls.bases, unparse(b, src))
	for kw in keywords do append(&cls.modifiers, fmt.aprintf("%s=%s", text(core.field(kw, "name"), src), unparse(core.field(kw, "value"), src)))
	cls.location = core.Source_Location{file = file, start_line = core.start_line(node), end_line = end_line(node)}
	body := core.field(node, "body")
	cls.description = docstring(body, src)
	cls.rules = extract_rules(decs[:], src, im)
	for stmt in core.named_children(body) {
		switch type_of(stmt) {
		case "expression_statement":
			if core.named_child_count(stmt) != 1 do continue
			a := core.named_child(stmt, 0)
			if type_of(a) != "assignment" do continue
			targets, value, annotation := assignment_parts(a)
			if !core.node_is_null(annotation) {
				if type_of(targets[0]) != "identifier" do continue
				tn := text(targets[0], src)
				attr := core.Attribute{name = tn, type = unparse(annotation, src), visibility = visibility(tn), is_static = true}
				if !core.node_is_null(value) do attr.default = unparse(value, src)
				append(&cls.attributes, attr)
				continue
			}
			for t in targets {
				if type_of(t) != "identifier" do continue
				tn := text(t, src)
				attr := core.Attribute{name = tn, visibility = visibility(tn), is_static = true}
				if !core.node_is_null(value) do attr.default = unparse_value(value, src)
				append(&cls.attributes, attr)
			}
		case "function_definition", "decorated_definition":
			fn := stmt if type_of(stmt) == "function_definition" else core.field(stmt, "definition")
			if type_of(fn) != "function_definition" do continue
			append(&cls.operations, operation_from_func(fn, src, im))
			for d in body_type_refs(fn, src) do append(&cls.dependencies, d)
			if text(core.field(fn, "name"), src) == "__init__" {
				for attr in instance_attributes(fn, src) {
					dup := false
					for x in cls.attributes do if x.name == attr.name do dup = true
					if !dup do append(&cls.attributes, attr)
				}
			}
		}
	}
	cls.dependencies = core.dedupe(cls.dependencies[:], name)
	return cls
}

// A value that may be a bare tuple (`x = 1, 2`).
@(private)
unparse_value :: proc(n: Node, src: string) -> string {
	return unparse(n, src)
}

@(private)
operation_from_func :: proc(fn: Node, src: string, im: ^Import_Map) -> core.Operation {
	name := text(core.field(fn, "name"), src)
	decs := decorators(fn)
	op := core.Operation{name = name, visibility = visibility(name)}
	if ret := core.field(fn, "return_type"); !core.node_is_null(ret) do op.return_type = unparse(ret, src)
	for d in decs {
		u := unparse(d, src)
		if u == "staticmethod" do op.is_static = true
		if u == "abstractmethod" || u == "abc.abstractmethod" do op.is_abstract = true
	}
	op.description = docstring(core.field(fn, "body"), src)
	op.rules = extract_rules(decs[:], src, im)
	// posonlyargs + args, then kwonlyargs; `*args` / `**kwargs` are not listed.
	for p in core.named_children(core.field(fn, "parameters")) {
		pname, ptype, pdefault := "", "", Maybe(string)(nil)
		switch type_of(p) {
		case "identifier":
			pname = text(p, src)
		case "typed_parameter":
			first := core.named_child(p, 0)
			if type_of(first) != "identifier" do continue
			pname = text(first, src)
			ptype = unparse(core.field(p, "type"), src)
		case "default_parameter":
			pname = text(core.field(p, "name"), src)
			pdefault = unparse(core.field(p, "value"), src)
		case "typed_default_parameter":
			pname = text(core.field(p, "name"), src)
			ptype = unparse(core.field(p, "type"), src)
			pdefault = unparse(core.field(p, "value"), src)
		case:
			continue
		}
		if pname == "self" do continue
		append(&op.parameters, core.Parameter{name = pname, type = ptype, default = pdefault})
	}
	return op
}

// `self.x = ...` / `self.x: T = ...` anywhere in `__init__`, in walk order.
@(private)
instance_attributes :: proc(fn: Node, src: string) -> [dynamic]core.Attribute {
	out: [dynamic]core.Attribute
	for a in ast_walk(Ast{node = fn}) {
		n, is_assign := as_assignment(a)
		if !is_assign || type_of(n) != "assignment" do continue
		targets, _, annotation := assignment_parts(n)
		if !core.node_is_null(annotation) {
			if attr, ok := self_attr(targets[0], src); ok do append(&out, core.Attribute{name = attr, type = unparse(annotation, src), visibility = visibility(attr)})
			continue
		}
		for t in targets {
			if attr, ok := self_attr(t, src); ok do append(&out, core.Attribute{name = attr, visibility = visibility(attr)})
		}
	}
	return out
}

self_attr :: proc(n: Node, src: string) -> (string, bool) {
	t := unwrap(n)
	if type_of(t) != "attribute" do return "", false
	obj := unwrap(core.field(t, "object"))
	if type_of(obj) != "identifier" || text(obj, src) != "self" do return "", false
	return text(core.field(t, "attribute"), src), true
}

@(private)
visibility :: proc(name: string) -> core.Visibility {
	if strings.has_prefix(name, "__") && !strings.has_suffix(name, "__") do return .Private
	if strings.has_prefix(name, "_") do return .Protected
	return .Public
}

// PascalCase `Name`s anywhere in a function, decorators and annotations
// included, in `ast.walk` order.
@(private)
body_type_refs :: proc(fn: Node, src: string) -> [dynamic]string {
	out: [dynamic]string
	start := fn
	if parent := core.node_parent(fn); !core.node_is_null(parent) && type_of(parent) == "decorated_definition" do start = parent
	for a in ast_walk(Ast{node = start}) {
		if !is_name(a) do continue
		t := text(a.node, src)
		if !core.contains_str(out[:], t) && core.is_pascal_ident(t) do append(&out, t)
	}
	return out
}
