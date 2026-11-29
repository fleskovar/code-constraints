// Where a model comes from: a snapshot of the code, or a design
// (`core/provenance.py`). The git state is read with the `git` program.
package core

import "core:crypto"
import "core:fmt"
import "core:os"
import "core:strings"

// Run a program and return its stdout, trimmed. `ok` is false when it could
// not start or exited non-zero.
run_capture :: proc(command: []string, working_dir := "") -> (out: string, ok: bool) {
	state, stdout, _, err := os.process_exec(os.Process_Desc{command = command, working_dir = working_dir}, context.allocator)
	if err != nil || !state.exited || state.exit_code != 0 do return "", false
	return strings.trim_space(string(stdout)), true
}

new_info_id :: proc() -> string {
	buf: [6]byte
	crypto.rand_bytes(buf[:])
	return hex_lower(buf[:])
}

// The info of a snapshot of `source`: its git commit, branch and dirty state.
snapshot_info :: proc(source: string) -> ^Model_Info {
	info := new(Model_Info)
	info.kind = "snapshot"
	info.id = new_info_id()
	info.created = now_stamp()
	info.author = actor()
	read_git(source, info)
	return info
}

@(private = "file")
read_git :: proc(source: string, info: ^Model_Info) {
	dir := absolute_path(source)
	top, ok := run_capture({"git", "rev-parse", "--show-toplevel"}, dir)
	if !ok do return
	commit, has_commit := run_capture({"git", "rev-parse", "HEAD"}, dir)
	if !has_commit do return
	branch, _ := run_capture({"git", "symbolic-ref", "--short", "-q", "HEAD"}, dir)
	rel, rel_ok := os.get_relative_path(absolute_path(top), dir, context.allocator)
	if rel_ok != nil do return
	rel = to_slash(rel)
	if rel == "" do rel = "."
	cmd: [dynamic]string
	append(&cmd, "git", "status", "--porcelain", "--untracked-files=normal")
	if rel != "." do append(&cmd, "--", ".")
	status, st_ok := run_capture(cmd[:], dir)
	info.commit = commit
	info.branch = branch
	info.dirty = st_ok && status != ""
	info.source = rel
}

// Give a parsed model the info of a snapshot of its root, unless it has one.
stamp_snapshot :: proc(project: ^Project) -> ^Project {
	if project.info == nil && project.root_path != "" do project.info = snapshot_info(project.root_path)
	return project
}

// `info` as the starting point of another model: no chain, no reasons.
shallow_info :: proc(info: ^Model_Info) -> ^Model_Info {
	out := new(Model_Info)
	out^ = info^
	out.based_on = nil
	out.notes = {}
	out.rationale = ""
	return out
}

start_design :: proc(base: ^Model_Info, title := "", rationale := "") -> ^Model_Info {
	info := new(Model_Info)
	info.kind = "design"
	info.id = new_info_id()
	info.title = strings.trim_space(title)
	info.created = now_stamp()
	info.author = actor()
	info.rationale = strings.trim_space(rationale)
	if base != nil {
		info.based_on = shallow_info(base)
		if base.kind == "design" do info.notes = str_map_clone(base.notes)
	}
	return info
}

as_design :: proc(info: ^Model_Info, base: ^Model_Info = nil, title := "", rationale := "") -> ^Model_Info {
	if info != nil && info.kind == "design" {
		out := new(Model_Info)
		out^ = info^
		if t := strings.trim_space(title); t != "" do out.title = t
		if r := strings.trim_space(rationale); r != "" do out.rationale = r
		if out.based_on == nil && base != nil do out.based_on = shallow_info(base)
		return out
	}
	return start_design(info if info != nil else base, title, rationale)
}

// The info of a model that becomes the goal (`.cdec/reference.xmi`).
declare_goal :: proc(info: ^Model_Info, source: string, title := "", rationale := "") -> ^Model_Info {
	needs_base := info == nil || (info.kind == "design" && info.based_on == nil)
	base: ^Model_Info = nil
	if needs_base && source != "" do base = snapshot_info(source)
	return as_design(info, base, title, rationale)
}

// One line for a person: what the model is, and where it comes from.
info_summary :: proc(info: ^Model_Info) -> string {
	if info == nil do return "No provenance: the model is older than the metadata, or hand-written."
	on := fmt.aprintf(", %s", info.created[:min(10, len(info.created))]) if info.created != "" else ""
	if info.kind == "design" {
		name := fmt.aprintf("Design \"%s\"", info.title) if info.title != "" else "Design"
		base := ", with no starting point"
		if info.based_on != nil do base = fmt.aprintf(", based on %s", info_ref(info.based_on))
		return fmt.aprintf("%s%s%s", name, base, on)
	}
	return fmt.aprintf("Snapshot %s%s", info_at(info), on)
}

@(private = "file")
info_ref :: proc(info: ^Model_Info) -> string {
	if info.kind == "design" {
		if info.title != "" do return fmt.aprintf("the design \"%s\"", info.title)
		return fmt.aprintf("the design %s", info.id)
	}
	return fmt.aprintf("the snapshot %s", info_at(info))
}

@(private = "file")
info_at :: proc(info: ^Model_Info) -> string {
	where_ := fmt.aprintf("of %s ", info.source) if info.source != "" && info.source != "." else ""
	if info.commit == "" {
		if where_ != "" do return strings.trim_space(fmt.aprintf("%s(not in git)", where_))
		return "(not in git)"
	}
	extra: [dynamic]string
	if info.branch != "" do append(&extra, info.branch)
	if info.dirty do append(&extra, "uncommitted changes")
	tail := fmt.aprintf(" (%s)", strings.join(extra[:], ", ")) if len(extra) > 0 else ""
	return fmt.aprintf("%sat %s%s", where_, info.commit[:min(7, len(info.commit))], tail)
}
