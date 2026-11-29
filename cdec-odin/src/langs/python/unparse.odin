// The Python tool reads source with CPython's `ast`. This port reads a
// tree-sitter tree, so two `ast` behaviours are emulated here:
//
// * `ast.unparse`: types, defaults and tag arguments are normalised text
//   (`"domain"` becomes `'domain'`, `x|y` becomes `x | y`). The model stores
//   that text, and the diff matches members by it.
// * `ast.walk`: a breadth-first walk over the AST. `ast_kids` lists the
//   children that the AST node has, in its field order, so the walk visits
//   names, calls and assignments in the order of the Python tool.
package lang_python

import "core:fmt"
import "core:strconv"
import "core:strings"
import "cdec:core"

Node :: core.Node
text :: core.node_text
type_of :: core.node_type

// Strip the wrappers that are not AST nodes of their own.
unwrap :: proc(n: Node) -> Node {
	cur := n
	for {
		switch type_of(cur) {
		case "type", "parenthesized_expression":
			if core.named_child_count(cur) == 1 {
				inner := core.named_child(cur, 0)
				// `(a, b)` is a tuple; `(x)` is `x`.
				if type_of(inner) == "comment" do return cur
				cur = inner
				continue
			}
		}
		return cur
	}
}

@(private = "file")
non_comment_named :: proc(n: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for c in core.named_children(n) do if type_of(c) != "comment" do append(&out, c)
	return out
}

@(private = "file")
join_unparsed :: proc(nodes: []Node, src: string, sep := ", ") -> string {
	parts: [dynamic]string
	for n in nodes do append(&parts, unparse(n, src))
	return strings.join(parts[:], sep)
}

// The value of a string node (`string` or `concatenated_string`), or false
// for an f-string.
string_value :: proc(n: Node, src: string) -> (string, bool) {
	if type_of(n) == "concatenated_string" {
		b := strings.builder_make()
		for part in non_comment_named(n) {
			v, ok := string_value(part, src)
			if !ok do return "", false
			strings.write_string(&b, v)
		}
		return strings.to_string(b), true
	}
	if type_of(n) != "string" do return "", false
	for c in core.named_children(n) do if type_of(c) == "interpolation" do return "", false
	return core.py_eval_string_literal(text(n, src))
}

@(private = "file")
is_bytes_literal :: proc(n: Node, src: string) -> bool {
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

// `repr(bytes)`
@(private = "file")
bytes_repr :: proc(v: string) -> string {
	b := strings.builder_make()
	quote: byte = '\''
	if strings.contains_rune(v, '\'') && !strings.contains_rune(v, '"') do quote = '"'
	strings.write_byte(&b, 'b')
	strings.write_byte(&b, quote)
	for i in 0 ..< len(v) {
		c := v[i]
		switch {
		case c == quote || c == '\\':
			strings.write_byte(&b, '\\')
			strings.write_byte(&b, c)
		case c == '\t':
			strings.write_string(&b, `\t`)
		case c == '\n':
			strings.write_string(&b, `\n`)
		case c == '\r':
			strings.write_string(&b, `\r`)
		case c < ' ' || c >= 0x7f:
			fmt.sbprintf(&b, "\\x%02x", c)
		case:
			strings.write_byte(&b, c)
		}
	}
	strings.write_byte(&b, quote)
	return strings.to_string(b)
}

// `ast.unparse` of an integer literal: the decimal value.
@(private = "file")
unparse_int :: proc(t: string) -> string {
	clean, _ := strings.remove_all(t, "_", context.temp_allocator)
	lower := strings.to_lower(clean, context.temp_allocator)
	base := 10
	digits := lower
	switch {
	case strings.has_prefix(lower, "0x"):
		base, digits = 16, lower[2:]
	case strings.has_prefix(lower, "0o"):
		base, digits = 8, lower[2:]
	case strings.has_prefix(lower, "0b"):
		base, digits = 2, lower[2:]
	}
	if strings.has_suffix(lower, "j") || strings.has_suffix(lower, "l") do return t
	v, ok := strconv.parse_u128_of_base(digits, base)
	if !ok do return clean
	return fmt.aprintf("%v", v)
}

@(private = "file")
unparse_float :: proc(t: string) -> string {
	clean, _ := strings.remove_all(t, "_", context.temp_allocator)
	if strings.has_suffix(clean, "j") || strings.has_suffix(clean, "J") do return clean
	f, ok := strconv.parse_f64(clean)
	if !ok do return clean
	if f > 1.7976931348623157e308 do return "1e309"
	return core.py_float_repr(f)
}

// `ast.unparse(node)` for the expressions that occur in annotations,
// defaults, base lists and decorators. Anything else is its source text with
// the whitespace collapsed.
unparse :: proc(node: Node, src: string) -> string {
	n := unwrap(node)
	switch type_of(n) {
	case "identifier", "keyword_identifier":
		return text(n, src)
	case "true":
		return "True"
	case "false":
		return "False"
	case "none":
		return "None"
	case "ellipsis":
		return "..."
	case "integer":
		return unparse_int(text(n, src))
	case "float":
		return unparse_float(text(n, src))
	case "string", "concatenated_string":
		if v, ok := string_value(n, src); ok {
			if is_bytes_literal(n, src) do return bytes_repr(v)
			return core.py_repr(v)
		}
	case "attribute":
		return fmt.aprintf("%s.%s", unparse(core.field(n, "object"), src), text(core.field(n, "attribute"), src))
	case "subscript":
		subs: [dynamic]Node
		for c, i in core.children(n) do if core.child_field_name(n, i) == "subscript" do append(&subs, c)
		return fmt.aprintf("%s[%s]", unparse(core.field(n, "value"), src), join_unparsed(subs[:], src))
	case "generic_type":
		kids := non_comment_named(n)
		if len(kids) == 2 do return fmt.aprintf("%s%s", unparse(kids[0], src), unparse(kids[1], src))
	case "type_parameter":
		return fmt.aprintf("[%s]", join_unparsed(non_comment_named(n)[:], src))
	case "member_type":
		kids := non_comment_named(n)
		if len(kids) == 2 do return fmt.aprintf("%s.%s", unparse(kids[0], src), text(kids[1], src))
	case "union_type":
		return join_unparsed(non_comment_named(n)[:], src, " | ")
	case "splat_type":
		return fmt.aprintf("*%s", unparse(core.named_child(n, 0), src))
	case "call":
		return fmt.aprintf("%s(%s)", unparse(core.field(n, "function"), src), unparse_args(core.field(n, "arguments"), src))
	case "keyword_argument":
		return fmt.aprintf("%s=%s", text(core.field(n, "name"), src), unparse(core.field(n, "value"), src))
	case "list_splat", "list_splat_pattern":
		return fmt.aprintf("*%s", unparse(core.named_child(n, 0), src))
	case "dictionary_splat", "dictionary_splat_pattern":
		return fmt.aprintf("**%s", unparse(core.named_child(n, 0), src))
	case "list", "list_pattern":
		return fmt.aprintf("[%s]", join_unparsed(non_comment_named(n)[:], src))
	case "set":
		return strings.concatenate({"{", join_unparsed(non_comment_named(n)[:], src), "}"})
	case "tuple", "expression_list", "pattern_list", "tuple_pattern":
		items := non_comment_named(n)
		if len(items) == 1 do return fmt.aprintf("(%s,)", unparse(items[0], src))
		return fmt.aprintf("(%s)", join_unparsed(items[:], src))
	case "dictionary":
		return strings.concatenate({"{", join_unparsed(non_comment_named(n)[:], src), "}"})
	case "pair":
		return fmt.aprintf("%s: %s", unparse(core.field(n, "key"), src), unparse(core.field(n, "value"), src))
	case "binary_operator":
		op := text(core.field(n, "operator"), src)
		return fmt.aprintf("%s %s %s", unparse_operand(core.field(n, "left"), src), op, unparse_operand(core.field(n, "right"), src))
	case "boolean_operator":
		op := text(core.field(n, "operator"), src)
		return fmt.aprintf("%s %s %s", unparse_operand(core.field(n, "left"), src), op, unparse_operand(core.field(n, "right"), src))
	case "unary_operator":
		op := text(core.field(n, "operator"), src)
		return fmt.aprintf("%s%s", op, unparse_operand(core.field(n, "argument"), src))
	case "not_operator":
		return fmt.aprintf("not %s", unparse_operand(core.field(n, "argument"), src))
	case "comparison_operator":
		b := strings.builder_make()
		first := true
		for c in core.children(n) {
			if type_of(c) == "comment" do continue
			if !first do strings.write_byte(&b, ' ')
			first = false
			if core.is_named(c) do strings.write_string(&b, unparse_operand(c, src))
			else do strings.write_string(&b, core.collapse_ws(text(c, src)))
		}
		return strings.to_string(b)
	case "conditional_expression":
		kids := non_comment_named(n)
		if len(kids) == 3 do return fmt.aprintf("%s if %s else %s", unparse(kids[0], src), unparse(kids[1], src), unparse(kids[2], src))
	case "await":
		return fmt.aprintf("await %s", unparse(core.named_child(n, 0), src))
	case "named_expression":
		return fmt.aprintf("(%s := %s)", text(core.field(n, "name"), src), unparse(core.field(n, "value"), src))
	case "lambda":
		params := core.field(n, "parameters")
		body := unparse(core.field(n, "body"), src)
		if core.node_is_null(params) do return fmt.aprintf("lambda: %s", body)
		return fmt.aprintf("lambda %s: %s", unparse_params(params, src), body)
	case "slice":
		return unparse_slice(n, src)
	case "parenthesized_expression":
		return fmt.aprintf("(%s)", join_unparsed(non_comment_named(n)[:], src))
	}
	return core.collapse_ws(text(n, src))
}

// An operand of an operator: a compound expression keeps its parentheses.
@(private = "file")
unparse_operand :: proc(n: Node, src: string) -> string {
	if core.node_is_null(n) do return ""
	if type_of(n) == "parenthesized_expression" && core.named_child_count(n) == 1 {
		inner := core.named_child(n, 0)
		switch type_of(inner) {
		case "binary_operator", "boolean_operator", "not_operator", "comparison_operator", "conditional_expression", "lambda", "unary_operator", "await":
			return fmt.aprintf("(%s)", unparse(inner, src))
		}
	}
	return unparse(n, src)
}

@(private = "file")
unparse_slice :: proc(n: Node, src: string) -> string {
	b := strings.builder_make()
	for c in core.children(n) {
		if type_of(c) == ":" do strings.write_byte(&b, ':')
		else if core.is_named(c) do strings.write_string(&b, unparse(c, src))
	}
	return strings.to_string(b)
}

@(private = "file")
unparse_args :: proc(args: Node, src: string) -> string {
	if core.node_is_null(args) do return ""
	if type_of(args) == "generator_expression" do return unparse(args, src)
	return join_unparsed(non_comment_named(args)[:], src)
}

@(private = "file")
unparse_params :: proc(params: Node, src: string) -> string {
	parts: [dynamic]string
	for p in non_comment_named(params) {
		switch type_of(p) {
		case "default_parameter":
			append(&parts, fmt.aprintf("%s=%s", text(core.field(p, "name"), src), unparse(core.field(p, "value"), src)))
		case "keyword_separator":
			append(&parts, "*")
		case "positional_separator":
			append(&parts, "/")
		case:
			append(&parts, unparse(p, src))
		}
	}
	return strings.join(parts[:], ", ")
}

// The first line of `ast.unparse(stmt)`, which is what the activity labels use.
unparse_statement :: proc(stmt: Node, src: string) -> string {
	s := stmt
	if type_of(s) == "expression_statement" && core.named_child_count(s) == 1 do s = core.named_child(s, 0)
	switch type_of(s) {
	case "assignment":
		targets, value, annotation := assignment_parts(s)
		if !core.node_is_null(annotation) {
			out := fmt.aprintf("%s: %s", unparse(targets[0], src), unparse(annotation, src))
			if !core.node_is_null(value) do out = fmt.aprintf("%s = %s", out, unparse(value, src))
			return out
		}
		parts: [dynamic]string
		for t in targets do append(&parts, unparse_target(t, src))
		append(&parts, unparse_target(value, src))
		return strings.join(parts[:], " = ")
	case "augmented_assignment":
		return fmt.aprintf("%s %s %s", unparse_target(core.field(s, "left"), src), text(core.field(s, "operator"), src), unparse(core.field(s, "right"), src))
	case "return_statement":
		if core.named_child_count(s) == 0 do return "return"
		return fmt.aprintf("return %s", unparse_target(core.named_child(s, 0), src))
	case "pass_statement":
		return "pass"
	case "break_statement":
		return "break"
	case "continue_statement":
		return "continue"
	case "raise_statement":
		kids := non_comment_named(s)
		if len(kids) == 0 do return "raise"
		return fmt.aprintf("raise %s", unparse(kids[0], src))
	case "delete_statement":
		return fmt.aprintf("del %s", unparse_target(core.named_child(s, 0), src))
	case "assert_statement":
		return fmt.aprintf("assert %s", join_unparsed(non_comment_named(s)[:], src))
	case "if_statement":
		return fmt.aprintf("if %s:", unparse(core.field(s, "condition"), src))
	case "while_statement":
		return fmt.aprintf("while %s:", unparse(core.field(s, "condition"), src))
	case "for_statement":
		return fmt.aprintf("for %s in %s:", unparse_target(core.field(s, "left"), src), unparse_target(core.field(s, "right"), src))
	case "try_statement":
		return "try:"
	case "string", "concatenated_string", "call", "attribute", "identifier", "await", "subscript", "binary_operator", "list", "tuple", "dictionary":
		return unparse(s, src)
	}
	first := text(s, src)
	if nl := strings.index_byte(first, '\n'); nl >= 0 do first = first[:nl]
	return core.collapse_ws(first)
}

// A target or value that is a bare tuple (`a, b = ...`) prints without parentheses.
@(private = "file")
unparse_target :: proc(n: Node, src: string) -> string {
	switch type_of(n) {
	case "pattern_list", "expression_list":
		return join_unparsed(non_comment_named(n)[:], src)
	}
	return unparse(n, src)
}

// `a = b = v` -> ([a, b], v). `x: T = v` -> ([x], v, T).
assignment_parts :: proc(n: Node) -> (targets: [dynamic]Node, value: Node, annotation: Node) {
	cur := n
	for {
		append(&targets, core.field(cur, "left"))
		annotation = core.field(cur, "type")
		right := core.field(cur, "right")
		if !core.node_is_null(right) && type_of(right) == "assignment" && core.node_is_null(annotation) {
			cur = right
			continue
		}
		value = right
		return
	}
}

// ---------- the AST shape ----------

// A node of the AST walk. `kind` marks the nodes that exist in the AST but
// not in the tree-sitter tree (an `elif` is an `If` in `orelse`; an
// `except` clause is an `ExceptHandler` that holds its body).
Ast :: struct {
	node:  Node,
	kind:  enum {
		Node,
		Elif, // node is the elif_clause; rest holds the clauses after it
		Handler,
		Keyword,
		Arguments,
		Arg, // a parameter: its only child is the annotation
		Group, // a tuple with no node of its own: the children are `rest`
	},
	rest:  []Node,
}

@(private = "file")
block_stmts :: proc(block: Node, out: ^[dynamic]Ast) {
	if core.node_is_null(block) do return
	// A module holds its statements the way a block does. Anything else is
	// one statement (`if x: y` with no block).
	if t := type_of(block); t != "block" && t != "module" {
		append(out, Ast{node = block})
		return
	}
	for c in core.named_children(block) do if type_of(c) != "comment" do append(out, Ast{node = c})
}

// The clauses of an if statement after its consequence (`elif`/`else`).
if_alternatives :: proc(n: Node) -> [dynamic]Node {
	out: [dynamic]Node
	for c, i in core.children(n) do if core.child_field_name(n, i) == "alternative" do append(&out, c)
	return out
}

// `orelse` of an If: a nested If for an `elif`, else the `else` body.
@(private = "file")
orelse :: proc(alts: []Node, out: ^[dynamic]Ast) {
	if len(alts) == 0 do return
	if type_of(alts[0]) == "elif_clause" {
		append(out, Ast{node = alts[0], kind = .Elif, rest = alts[1:]})
		return
	}
	block_stmts(core.field(alts[0], "body"), out)
}

// The children of an AST node, in its field order.
ast_kids :: proc(a: Ast) -> [dynamic]Ast {
	out: [dynamic]Ast
	add :: proc(out: ^[dynamic]Ast, n: Node) {
		if !core.node_is_null(n) && type_of(n) != "comment" do append(out, Ast{node = unwrap_expr(n)})
	}
	switch a.kind {
	case .Elif:
		add(&out, core.field(a.node, "condition"))
		block_stmts(core.field(a.node, "consequence"), &out)
		orelse(a.rest, &out)
		return out
	case .Handler:
		kids := non_comment_named(a.node)
		if len(kids) > 0 && type_of(kids[0]) != "block" {
			t := kids[0]
			if type_of(t) == "as_pattern" && core.named_child_count(t) > 0 do t = core.named_child(t, 0)
			add(&out, t)
		}
		for k in kids do if type_of(k) == "block" do block_stmts(k, &out)
		return out
	case .Keyword:
		add(&out, core.field(a.node, "value"))
		return out
	case .Arg:
		add(&out, core.field(a.node, "type"))
		return out
	case .Group:
		for c in a.rest do add(&out, c)
		return out
	case .Arguments:
		// posonlyargs + args + vararg + kwonlyargs (each an `arg` holding its
		// annotation), then kw_defaults, kwarg, defaults.
		defaults: [dynamic]Node
		kw_defaults: [dynamic]Node
		after_star := false
		for p in non_comment_named(a.node) {
			t := type_of(p)
			switch t {
			case "keyword_separator":
				after_star = true
				continue
			case "positional_separator":
				continue
			case "list_splat_pattern":
				after_star = true
			}
			append(&out, Ast{node = p, kind = .Arg})
			if t == "default_parameter" || t == "typed_default_parameter" {
				if after_star do append(&kw_defaults, core.field(p, "value"))
				else do append(&defaults, core.field(p, "value"))
			}
		}
		for d in kw_defaults do add(&out, d)
		for d in defaults do add(&out, d)
		return out
	case .Node:
	}
	n := a.node
	switch type_of(n) {
	case "module", "block":
		block_stmts(n, &out)
	case "decorated_definition":
		def := core.field(n, "definition")
		kids := ast_kids(Ast{node = def})
		// FunctionDef: args, body, decorator_list, returns.
		// ClassDef: bases, keywords, body, decorator_list.
		decorators: [dynamic]Ast
		for c in core.named_children(n) do if type_of(c) == "decorator" && core.named_child_count(c) > 0 do append(&decorators, Ast{node = unwrap_expr(core.named_child(c, 0))})
		returns := core.field(def, "return_type")
		if type_of(def) == "function_definition" && !core.node_is_null(returns) && len(kids) > 0 {
			last := pop(&kids)
			for k in kids do append(&out, k)
			for d in decorators do append(&out, d)
			append(&out, last)
		} else {
			for k in kids do append(&out, k)
			for d in decorators do append(&out, d)
		}
	case "function_definition":
		params := core.field(n, "parameters")
		if !core.node_is_null(params) do append(&out, Ast{node = params, kind = .Arguments})
		block_stmts(core.field(n, "body"), &out)
		add(&out, core.field(n, "return_type"))
	case "class_definition":
		if args := core.field(n, "superclasses"); !core.node_is_null(args) {
			for c in non_comment_named(args) do if type_of(c) != "keyword_argument" do add(&out, c)
			for c in non_comment_named(args) do if type_of(c) == "keyword_argument" do append(&out, Ast{node = c, kind = .Keyword})
		}
		block_stmts(core.field(n, "body"), &out)
	case "expression_statement":
		kids := non_comment_named(n)
		if len(kids) == 1 && is_assignment(kids[0]) do return ast_kids(Ast{node = kids[0]})
		// An `Expr` statement: its one child is the value (a tuple for `a, b`).
		if len(kids) == 1 do add(&out, kids[0])
		else if len(kids) > 1 do append(&out, Ast{node = n, kind = .Group, rest = kids[:]})
	case "assignment":
		targets, value, annotation := assignment_parts(n)
		for t in targets do add(&out, t)
		add(&out, annotation)
		add(&out, value)
	case "augmented_assignment":
		add(&out, core.field(n, "left"))
		add(&out, core.field(n, "right"))
	case "if_statement":
		add(&out, core.field(n, "condition"))
		block_stmts(core.field(n, "consequence"), &out)
		alts := if_alternatives(n)
		orelse(alts[:], &out)
	case "for_statement":
		add(&out, core.field(n, "left"))
		add(&out, core.field(n, "right"))
		block_stmts(core.field(n, "body"), &out)
		if alt := core.field(n, "alternative"); !core.node_is_null(alt) do block_stmts(core.field(alt, "body"), &out)
	case "while_statement":
		add(&out, core.field(n, "condition"))
		block_stmts(core.field(n, "body"), &out)
		if alt := core.field(n, "alternative"); !core.node_is_null(alt) do block_stmts(core.field(alt, "body"), &out)
	case "try_statement":
		block_stmts(core.field(n, "body"), &out)
		for c in core.named_children(n) {
			switch type_of(c) {
			case "except_clause", "except_group_clause":
				append(&out, Ast{node = c, kind = .Handler})
			}
		}
		for c in core.named_children(n) {
			if type_of(c) == "else_clause" do block_stmts(core.field(c, "body"), &out)
		}
		for c in core.named_children(n) {
			if type_of(c) == "finally_clause" {
				for k in non_comment_named(c) do block_stmts(k, &out)
			}
		}
	case "with_statement":
		for c in core.named_children(n) {
			if type_of(c) == "with_clause" {
				for item in non_comment_named(c) do add(&out, item)
			}
		}
		block_stmts(core.field(n, "body"), &out)
	case "call":
		add(&out, core.field(n, "function"))
		args := core.field(n, "arguments")
		if !core.node_is_null(args) {
			if type_of(args) == "generator_expression" {
				add(&out, args)
			} else {
				for c in non_comment_named(args) do if type_of(c) != "keyword_argument" do add(&out, c)
				for c in non_comment_named(args) do if type_of(c) == "keyword_argument" do append(&out, Ast{node = c, kind = .Keyword})
			}
		}
	case "attribute":
		add(&out, core.field(n, "object"))
	case "subscript":
		add(&out, core.field(n, "value"))
		for c, i in core.children(n) do if core.child_field_name(n, i) == "subscript" do add(&out, c)
	case "generic_type":
		for c in non_comment_named(n) {
			if type_of(c) == "type_parameter" do for t in non_comment_named(c) do add(&out, t)
			else do add(&out, c)
		}
	case "keyword_argument":
		add(&out, core.field(n, "value"))
	case "identifier", "string", "integer", "float", "true", "false", "none":
	// leaves (an f-string keeps its interpolations below)
	case "global_statement", "nonlocal_statement", "import_statement", "import_from_statement", "future_import_statement":
	case "lambda":
		if params := core.field(n, "parameters"); !core.node_is_null(params) do append(&out, Ast{node = params, kind = .Arguments})
		add(&out, core.field(n, "body"))
	case:
		for c in non_comment_named(n) do add(&out, c)
	}
	if type_of(n) == "string" {
		for c in core.named_children(n) {
			if type_of(c) == "interpolation" && core.named_child_count(c) > 0 do add(&out, core.named_child(c, 0))
		}
	}
	return out
}

@(private = "file")
unwrap_expr :: proc(n: Node) -> Node {
	switch type_of(n) {
	case "type", "parenthesized_expression":
		if core.named_child_count(n) == 1 do return unwrap_expr(core.named_child(n, 0))
	}
	return n
}

// The assignment that a walk entry stands for. In the walk an assignment
// statement is its `expression_statement` (CPython's `Assign` node).
as_assignment :: proc(a: Ast) -> (Node, bool) {
	if a.kind != .Node do return {}, false
	n := a.node
	if type_of(n) == "expression_statement" && core.named_child_count(n) == 1 do n = core.named_child(n, 0)
	return n, is_assignment(n)
}

is_assignment :: proc(n: Node) -> bool {
	t := type_of(n)
	return t == "assignment" || t == "augmented_assignment"
}

// `ast.walk`: breadth first, the node itself first.
ast_walk :: proc(root: Ast) -> [dynamic]Ast {
	out: [dynamic]Ast
	append(&out, root)
	// Every entry is a distinct node of the subtree (plus a few virtual
	// ones), so a longer walk is a bug in `ast_kids` that would grow without
	// end. Stop it before it takes all the memory of the machine.
	limit := 2 * core.descendant_count(root.node) + 64
	for i := 0; i < len(out); i += 1 {
		for k in ast_kids(out[i]) do append(&out, k)
		if len(out) > limit do panic("ast_walk: the walk revisits nodes (a bug in ast_kids)")
	}
	return out
}

// Is this walk entry an AST `Name`? (`.Arguments` entries are `arg` nodes.)
is_name :: proc(a: Ast) -> bool {
	return a.kind == .Node && type_of(a.node) == "identifier"
}
