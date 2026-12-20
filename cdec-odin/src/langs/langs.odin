// Dispatch to the language packages: the parse (`lint/pipeline.parse_source`),
// the conformance analyzers and the lock fingerprinters.
package langs

import "core:fmt"
import "cdec:core"
import ts "deps:odin-tree-sitter"
import ts_cs "deps:odin-tree-sitter/parsers/c_sharp"
import ts_julia "deps:odin-tree-sitter/parsers/julia"
import ts_lua "deps:odin-tree-sitter/parsers/lua"
import ts_odin "deps:odin-tree-sitter/parsers/odin"
import ts_python "deps:odin-tree-sitter/parsers/python"
import ts_typescript "deps:odin-tree-sitter/parsers/typescript"
import lang_csharp "cdec:langs/csharp"
import lang_julia "cdec:langs/julia"
import lang_lua "cdec:langs/lua"
import lang_odin "cdec:langs/odin"
import lang_python "cdec:langs/python"
import lang_typescript "cdec:langs/typescript"

// Languages whose parsers recognise constraint tags.
TAGGED_LANGUAGES :: []string{"python", "csharp", "odin", "lua", "julia"}
// Languages with an AST fingerprinter.
LOCKABLE_LANGUAGES :: []string{"python", "csharp", "odin", "lua", "julia"}

parse_source :: proc(path: string, lang: string) -> (^core.Project, string) {
	switch lang {
	case "python":
		return lang_python.parse_project(path)
	case "csharp":
		return lang_csharp.parse_project(path)
	case "odin":
		return lang_odin.parse_project(path)
	case "lua":
		return lang_lua.parse_project(path)
	case "julia":
		return lang_julia.parse_project(path)
	case "typescript":
		return lang_typescript.parse_project(path)
	case "svelte":
		return lang_typescript.parse_svelte_project(path)
	}
	return nil, fmt.aprintf("unsupported language: %s", lang)
}

// Lockable elements with digests. `ok` is false for a language without a
// fingerprinter.
collect_lockables :: proc(root: string, lang: string, include_docstrings: bool) -> (targets: [dynamic]core.Lock_Target, ok: bool) {
	switch lang {
	case "python":
		return lang_python.collect_lockables(root, include_docstrings), true
	case "csharp":
		return lang_csharp.collect_lockables(root, include_docstrings), true
	case "odin":
		return lang_odin.collect_lockables(root, include_docstrings), true
	case "lua":
		return lang_lua.collect_lockables(root, include_docstrings), true
	case "julia":
		return lang_julia.collect_lockables(root, include_docstrings), true
	}
	return {}, false
}

// Body findings for no-instantiation, factory and immutable.
analyze_bodies :: proc(root: string, lang: string, project: ^core.Project) -> [dynamic]core.Finding {
	switch lang {
	case "python":
		return lang_python.analyze(root, project)
	case "csharp":
		return lang_csharp.analyze(root, project)
	case "odin":
		return lang_odin.analyze(root, project)
	case "lua":
		return lang_lua.analyze(root, project)
	case "julia":
		return lang_julia.analyze(root, project)
	}
	return {}
}

// The conformance engine (Engine B, `enforce/engine.py`): the cross-file
// `sealed` check on the model, then the body analysis of the language.
enforce :: proc(root: string, lang: string) -> (findings: [dynamic]core.Finding, err: string) {
	root_abs := core.absolute_path(root)
	project, perr := parse_source(root_abs, lang)
	if perr != "" do return {}, perr
	sealed: map[string]bool
	classes := core.iter_classes(project)
	for c in classes {
		for r in c.rules do if r.name == "sealed" do sealed[c.name] = true
	}
	if len(sealed) > 0 {
		for c in classes {
			for base in c.bases {
				short := core.last_segment(core.base_name(base)) // `Base<T>` subclasses `Base`
				if short in sealed && short != c.name {
					loc, has := c.location.?
					append(&findings, core.Finding{rule = "sealed", qualified_name = c.qualified_name, message = fmt.aprintf("'%s' subclasses sealed class '%s'; sealed types may not be subclassed.", c.qualified_name, short), detail = fmt.aprintf("base:%s", short), file = loc.file if has else "", line = loc.start_line if has else 0})
				}
			}
		}
	}
	for f in analyze_bodies(root_abs, lang, project) do append(&findings, f)
	return findings, ""
}

// The grammar of a language, for debugging tools.
ts_language :: proc(lang: string) -> ts.Language {
	switch lang {
	case "csharp":
		return ts_cs.tree_sitter_c_sharp()
	case "julia":
		return ts_julia.tree_sitter_julia()
	case "lua":
		return ts_lua.tree_sitter_lua()
	case "odin":
		return ts_odin.tree_sitter_odin()
	case "python":
		return ts_python.tree_sitter_python()
	}
	return ts_typescript.tree_sitter_typescript()
}
