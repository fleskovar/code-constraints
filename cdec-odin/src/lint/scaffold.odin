// `cdec init` (`cli/scaffold.py::init_cdec_config`): rules.yaml, the empty
// `rules/` folder, and a first reference snapshot of the source.
package lint

import "core:fmt"
import "core:os"
import "cdec:core"
import "cdec:langs"

// Scaffold `config_dir`. `source` is the text that goes into rules.yaml.
// Returns the files written.
init_config :: proc(config_dir, lang, source: string, force: bool) -> (written: [dynamic]string, err: string) {
	if !core.is_supported_language(lang) do return {}, fmt.aprintf("unsupported language: %s", lang)
	os.make_directory_all(config_dir)
	rules_file := core.join_path(config_dir, core.RULES_FILENAME)
	if core.is_file(rules_file) && !force do return {}, fmt.aprintf("refusing to overwrite %s (use force)", rules_file)
	text := core.format_template(RULES_TEMPLATE, {"lang", "source"}, {lang, core.to_slash(source)})
	if !core.write_text(rules_file, text) do return {}, fmt.aprintf("cannot write %s", rules_file)
	append(&written, rules_file)

	// The other rule layout, empty: it changes nothing until a file lands there.
	folder := core.join_path(config_dir, RULES_DIRNAME)
	os.make_directory_all(folder)
	keep := core.join_path(folder, ".gitkeep")
	if !core.is_file(keep) {
		core.write_text(keep, "")
		append(&written, keep)
	}
	gitignore := core.join_path(config_dir, ".gitignore")
	core.write_text(gitignore, "cache/\n")
	append(&written, gitignore)

	// The baseline every diff-scope rule needs, snapshotted now.
	if os.exists(source) {
		reference := core.join_path(config_dir, REFERENCE_FILENAME)
		project, perr := langs.parse_source(source, lang)
		if perr != "" do return written, perr
		if serr := core.save_model(project, reference); serr != "" do return written, serr
		append(&written, reference)
	}
	return written, ""
}
