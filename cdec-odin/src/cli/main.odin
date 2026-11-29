// `cdec`: the command-line front end (`cli/__main__.py`). The commands are
// structs that odin-cli fills from the flags; `normalize` runs first, because
// odin-cli stops at the first positional and reads the word after a bool
// flag as its value.
package main

import "base:runtime"
import "core:fmt"
import "core:os"
import "core:reflect"
import "core:strings"
import cli "deps:odin-cli"
import "cdec:core"

VERSION :: "0.1.1"

Parse :: struct {
	lang: string `cli:"lang/required"`,
	out:  string `cli:"out/required"`,
}
Convert :: struct {}
Diff :: struct {
	lang:    string `cli:"lang/required"`,
	out:     string `cli:"out/required"`,
	repo:    string `cli:"repo"`,
	subpath: string `cli:"subpath"`,
}
Diff_Vs_Xmi :: struct {
	lang: string `cli:"lang/required"`,
	out:  string `cli:"out/required"`,
}
Diff_Xmi :: struct {
	out: string `cli:"out/required"`,
}
Info :: struct {
	format: string `cli:"format"`,
}
Init :: struct {
	config: string `cli:"config"`,
	lang:   string `cli:"lang"`,
	source: string `cli:"source"`,
	force:  bool `cli:"force"`,
}
Check :: struct {
	config:               string `cli:"config"`,
	source:               string `cli:"source"`,
	lang:                 string `cli:"lang"`,
	rules_file:           string `cli:"R,rules-file"`,
	base_ref:             string `cli:"base-ref"`,
	reference:            string `cli:"reference"`,
	repo:                 string `cli:"repo"`,
	format:               string `cli:"format"`,
	json_out:             string `cli:"json-out"`,
	log_out:              string `cli:"log-out"`,
	fail_on:              string `cli:"fail-on"`,
	automatic_exceptions: string `cli:"A,automatic-exceptions"`,
	force:                bool `cli:"force"`,
	target:               string `cli:"target"`,
	bypass_locks:         bool `cli:"bypass-locks"`,
	bypass_reason:        string `cli:"bypass-reason"`,
	message:              string `cli:"m,message"`,
}
Exceptions_Review :: struct {
	config:    string `cli:"config"`,
	out:       string `cli:"o,out"`,
	source:    string `cli:"source"`,
	reference: string `cli:"reference"`,
	base_ref:  string `cli:"base-ref"`,
	repo:      string `cli:"repo"`,
	all:       bool `cli:"all"`,
	format:    string `cli:"format"`,
}
Exceptions_Patch :: struct {
	file:           string `cli:"f,file/required"`,
	config:         string `cli:"config"`,
	reason:         string `cli:"reason"`,
	source:         string `cli:"source"`,
	reference:      string `cli:"reference"`,
	base_ref:       string `cli:"base-ref"`,
	repo:           string `cli:"repo"`,
	dry_run:        bool `cli:"dry-run"`,
	ignore_unknown: bool `cli:"ignore-unknown"`,
}
Exceptions_Allow :: struct {
	config:    string `cli:"config"`,
	reason:    string `cli:"reason"`,
	source:    string `cli:"source"`,
	reference: string `cli:"reference"`,
	base_ref:  string `cli:"base-ref"`,
	repo:      string `cli:"repo"`,
	dry_run:   bool `cli:"dry-run"`,
}
Exceptions_Remove :: struct {
	config:  string `cli:"config"`,
	dry_run: bool `cli:"dry-run"`,
}
Exceptions_List :: struct {
	config: string `cli:"config"`,
	engine: string `cli:"engine"`,
	format: string `cli:"format"`,
}
Exceptions_Prune :: struct {
	config:    string `cli:"config"`,
	source:    string `cli:"source"`,
	reference: string `cli:"reference"`,
	base_ref:  string `cli:"base-ref"`,
	repo:      string `cli:"repo"`,
	dry_run:   bool `cli:"dry-run"`,
}
Reference_Set :: struct {
	reference: string `cli:"reference"`,
	config:    string `cli:"config"`,
	title:     string `cli:"title"`,
	message:   string `cli:"m,message"`,
}
Locks :: struct {
	source: string `cli:"source"`,
	lang:   string `cli:"lang"`,
	config: string `cli:"config"`,
	all:    bool `cli:"all"`,
}

// The engine commands of the Python bridge (`code_constraints/backend.py`).
// Not in the usage text: each prints JSON on stdout for a program to read.
Model :: struct {
	lang: string `cli:"lang/required"`,
}
Findings :: struct {
	lang: string `cli:"lang/required"`,
}
Lockables :: struct {
	lang:               string `cli:"lang/required"`,
	include_docstrings: bool `cli:"include-docstrings"`,
}
Abstractions :: struct {
	lang:       string `cli:"lang/required"`,
	threshold:  string `cli:"threshold"`,
	min_tokens: string `cli:"min-tokens"`,
}

Command :: union {
	Model,
	Findings,
	Lockables,
	Abstractions,
	Parse,
	Convert,
	Diff,
	Diff_Vs_Xmi,
	Diff_Xmi,
	Info,
	Init,
	Check,
	Exceptions_Review,
	Exceptions_Patch,
	Exceptions_Allow,
	Exceptions_Remove,
	Exceptions_List,
	Exceptions_Prune,
	Reference_Set,
	Locks,
}

USAGE :: `Usage: cdec COMMAND [ARGS] [OPTIONS]

Enforce architectural and implementation constraints on a codebase.

Model files (.xmi is XMI 2.1, .json is the editor JSON):
  parse PATH --lang L --out FILE        Parse a source tree into a model file
  convert SRC DEST                      Convert a model between XMI and JSON
  diff OLD_REF NEW_REF --lang L --out F Diff two git revisions
  diff-vs-xmi REF SOURCE --lang L --out F
                                        Diff a source tree against a model
  diff-xmi OLD NEW --out FILE           Diff two model files
  info FILE                             What a model is, and where it comes from

The gate (.cdec/rules.yaml):
  init [--config D] [--lang L] [--source S] [--force]
  check [--config D] [--source S] [-A rules|locks|reference|all] [--force]
        [--target GLOB] [--base-ref REF] [--reference F] [--format human|json]
        [--json-out F] [--log-out F] [--fail-on error|warning|none]
        [--bypass-locks] [--bypass-reason R] [-R NAME]
  locks [--all]                         What is lockable, tagged and recorded
  exceptions review|patch|allow|remove|list|prune
  reference set MODEL [--title T] [-m WHY]

Run "cdec COMMAND --help" for the options of one command.
`

Exit :: struct {
	code: int,
}

// Parse `argv` into a command, then run it.
main :: proc() {
	code := run(os.args[1:])
	os.exit(code)
}

GROUPS :: []string{"exceptions", "reference", "baseline"}

run :: proc(argv: []string) -> int {
	if len(argv) == 0 || argv[0] == "help" || argv[0] == "--help" || argv[0] == "-h" {
		fmt.print(USAGE)
		return 0 if len(argv) > 0 else 2
	}
	if argv[0] == "--version" || argv[0] == "version" {
		fmt.printf("cdec %s (odin port)\n", VERSION)
		return 0
	}
	name := argv[0]
	rest := argv[1:]
	if core.contains_str(GROUPS, name) {
		group := "exceptions" if name == "baseline" else name
		if len(rest) == 0 {
			fmt.eprintf("Usage: cdec %s SUBCOMMAND ...\n", group)
			return 2
		}
		name = fmt.aprintf("%s-%s", group, rest[0])
		rest = rest[1:]
	}
	tid, ok := command_type(name)
	if !ok {
		fmt.eprintf("Error: No such command '%s'.\n\n%s", name, USAGE)
		return 2
	}
	if len(rest) > 0 && (rest[0] == "--help" || rest[0] == "-h" || rest[0] == "help") {
		fmt.printf("Usage: cdec %s ", name)
		cli.print_help_for_struct_type_and_exit(tid)
		return 0
	}
	flags, positionals, nerr := normalize(tid, rest)
	if nerr != "" {
		fmt.eprintf("Error: %s\n", nerr)
		return 2
	}
	args: [dynamic]string
	append(&args, name)
	for f in flags do append(&args, f)
	command, _, perr := cli.parse_arguments_as_type(args[:], Command)
	if perr != nil {
		msg := ""
		if e, is_value := perr.(cli.Cli_Value_Parse_Error); is_value do msg = e.message
		fmt.eprintf("Error: %s\n", msg if msg != "" else "invalid arguments")
		return 2
	}
	return dispatch(command, positionals[:])
}

// The struct type of a command name (`diff-xmi` -> Diff_Xmi).
command_type :: proc(name: string) -> (typeid, bool) {
	info := runtime.type_info_base(type_info_of(Command)).variant.(runtime.Type_Info_Union)
	for v in info.variants {
		if strings.to_kebab_case(fmt.tprintf("%v", v.id)) == name do return v.id, true
	}
	return nil, false
}

Flag :: struct {
	short, long: string,
	is_bool:     bool,
}

@(private)
command_flags :: proc(tid: typeid) -> [dynamic]Flag {
	out: [dynamic]Flag
	for f in reflect.struct_fields_zipped(tid) {
		tag := reflect.struct_tag_get(f.tag, "cli")
		spec := tag
		if slash := strings.index_byte(spec, '/'); slash >= 0 do spec = spec[:slash]
		fl := Flag{is_bool = f.type.id == bool}
		if spec == "" {
			fl.long = strings.to_kebab_case(f.name)
		} else if comma := strings.index_byte(spec, ','); comma >= 0 {
			fl.short, fl.long = spec[:comma], spec[comma + 1:]
		} else {
			fl.long = spec
		}
		append(&out, fl)
	}
	return out
}

// Flags first (each with a value, `true` for a bool), positionals after,
// and a repeated flag as one comma-separated value.
normalize :: proc(tid: typeid, argv: []string) -> (flags: [dynamic]string, positionals: [dynamic]string, err: string) {
	known := command_flags(tid)
	values: core.Str_Map
	i := 0
	for i < len(argv) {
		a := argv[i]
		i += 1
		if !strings.has_prefix(a, "-") || a == "-" {
			append(&positionals, a)
			continue
		}
		if a == "--" {
			for p in argv[i:] do append(&positionals, p)
			break
		}
		name := strings.trim_left(a, "-")
		value := ""
		has_value := false
		if eq := strings.index_byte(name, '='); eq >= 0 {
			name, value, has_value = name[:eq], name[eq + 1:], true
		}
		flag: Flag
		found := false
		for k in known {
			if k.long == name || (k.short != "" && k.short == name) {
				flag, found = k, true
				break
			}
		}
		if !found do return {}, {}, fmt.aprintf("No such option: %s", a)
		if !has_value {
			if flag.is_bool {
				value = "true"
				if i < len(argv) && (argv[i] == "true" || argv[i] == "false") {
					value = argv[i]
					i += 1
				}
			} else {
				if i >= len(argv) do return {}, {}, fmt.aprintf("Option '%s' requires an argument.", a)
				value = argv[i]
				i += 1
			}
		}
		if old, dup := core.str_map_get(values, flag.long); dup && !flag.is_bool do value = fmt.aprintf("%s,%s", old, value)
		core.str_map_set(&values, flag.long, value)
	}
	for k, j in values.keys {
		append(&flags, fmt.aprintf("--%s", k))
		append(&flags, values.values[j])
	}
	return flags, positionals, ""
}

// Split a repeatable, comma-separated option.
split_csv :: proc(raw: string) -> [dynamic]string {
	out: [dynamic]string
	for part in strings.split(raw, ",") {
		p := strings.trim_space(part)
		if p != "" do append(&out, p)
	}
	return out
}

echo :: proc(args: ..any) {fmt.println(..args)}
echof :: proc(f: string, args: ..any) {fmt.printf(f, ..args);fmt.println()}
err_echo :: proc(f: string, args: ..any) {fmt.eprintf(f, ..args);fmt.eprintln()}

bad_parameter :: proc(f: string, args: ..any) -> int {
	fmt.eprint("Error: Invalid value: ")
	fmt.eprintf(f, ..args)
	fmt.eprintln()
	return 2
}

need_positionals :: proc(positionals: []string, names: ..string) -> (ok: bool) {
	if len(positionals) >= len(names) do return true
	fmt.eprintf("Error: Missing argument '%s'.\n", strings.to_upper(names[len(positionals)]))
	return false
}
