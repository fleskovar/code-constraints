// `cdec-dev dump SOURCE LANG OUT_DIR [FOLDER ...]`: the Odin side of the differential test
// (see tests/oracle.py and tests/run_diff.py).
package main

import "core:fmt"
import "core:os"
import "core:strings"
import "cdec:abstraction"
import "cdec:core"
import "cdec:langs"

main :: proc() {
	args := os.args
	if len(args) == 4 && args[1] == "tree" {
		data, _ := core.read_bytes(args[3])
		p := core.parse_with(langs.ts_language(args[2]), string(data))
		core.debug_tree(p.root, p.source)
		return
	}
	if len(args) < 5 || args[1] != "dump" {
		fmt.eprintln("usage: cdec-dev dump SOURCE LANG OUT_DIR [FOLDER ...]")
		os.exit(2)
	}
	source, lang, out := args[2], args[3], args[4]
	core.source_folders = args[5:]
	project, err := langs.parse_source(source, lang)
	if err != "" {
		fmt.eprintln(err)
		os.exit(1)
	}
	project.root_path = ""
	core.save_model(project, core.join_path(out, "model.xmi"))

	locks: core.List
	targets, _ := langs.collect_lockables(source, lang, false)
	for t in targets {
		m := core.new_map()
		core.map_set(m, "target", t.target)
		core.map_set(m, "kind", t.kind)
		core.map_set(m, "digest", t.digest)
		core.map_set(m, "algo", t.algo)
		core.map_set(m, "file", t.file)
		core.map_set(m, "line", i64(t.line))
		core.map_set(m, "declared", t.declared)
		append(&locks, m)
	}
	core.write_text(core.join_path(out, "locks.json"), strings.concatenate({core.json_dumps(locks, 2), "\n"}))

	findings: core.List
	found, _ := langs.enforce(source, lang)
	for f in found {
		m := core.new_map()
		core.map_set(m, "rule", f.rule)
		core.map_set(m, "qualified_name", f.qualified_name)
		core.map_set(m, "message", f.message)
		core.map_set(m, "file", f.file)
		core.map_set(m, "line", i64(f.line))
		core.map_set(m, "detail", f.detail)
		append(&findings, m)
	}
	core.write_text(core.join_path(out, "findings.json"), strings.concatenate({core.json_dumps(findings, 2), "\n"}))

	rows, _ := abstraction.find_candidates(source, lang, 0.8, 0)
	core.write_text(core.join_path(out, "abstractions.json"), strings.concatenate({core.json_dumps(abstraction.rows_to_json(rows[:]), 2), "\n"}))
}
