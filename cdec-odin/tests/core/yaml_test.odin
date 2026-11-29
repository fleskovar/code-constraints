// `odin test tests/core -collection:cdec=src -collection:deps=vendor`
//
// The YAML writer must quote like PyYAML, or the managed tail of rules.yaml
// changes bytes between the two tools. The expected values are the output of
// `yaml.safe_dump({"k": v}, allow_unicode=True, width=100000)`.
package core_test

import "core:testing"
import "cdec:core"

@(test)
yaml_quotes_like_pyyaml :: proc(t: ^testing.T) {
	// The library allocates into an arena, as the CLI and the MCP server use it.
	context.allocator = context.temp_allocator
	cases := [][2]string {
		{"->app.ui.View", "k: ->app.ui.View\n"},
		{"2026-08-04T09:00:00+00:00", "k: '2026-08-04T09:00:00+00:00'\n"},
		{"a: b", "k: 'a: b'\n"},
		{"x #y", "k: 'x #y'\n"},
		{"yes", "k: 'yes'\n"},
		{"null", "k: 'null'\n"},
		{"12", "k: '12'\n"},
		{"1.5", "k: '1.5'\n"},
		{"-x", "k: -x\n"},
		{"- x", "k: '- x'\n"},
		{"@a", "k: '@a'\n"},
		{"say \"hi\"", "k: say \"hi\"\n"},
		{"tab\there", "k: \"tab\\there\"\n"},
		{"", "k: ''\n"},
		{" lead", "k: ' lead'\n"},
		{"a,b", "k: a,b\n"},
		{"[x]", "k: '[x]'\n"},
		{"?a", "k: ?a\n"},
		{"'a", "k: '''a'\n"},
		{"a#b", "k: a#b\n"},
		{"0x1f", "k: '0x1f'\n"},
		{".5", "k: '.5'\n"},
		{"~", "k: '~'\n"},
		{"Off", "k: 'Off'\n"},
		{"1e3", "k: 1e3\n"},
		{"1_000", "k: '1_000'\n"},
		{"http://x", "k: http://x\n"},
		{"café: x", "k: 'café: x'\n"},
	}
	for c in cases {
		got := core.yaml_dump_section("k", c[0])
		testing.expectf(t, got == c[1], "%q: got %q, want %q", c[0], got, c[1])
	}
}

@(test)
yaml_reads_back_what_it_writes :: proc(t: ^testing.T) {
	// The library allocates into an arena, as the CLI and the MCP server use it.
	context.allocator = context.temp_allocator
	m := core.new_map()
	core.map_set(m, "target", "orders.Receipt.formatted")
	core.map_set(m, "via_pattern", true)
	core.map_set(m, "reason", "a: b # not a comment")
	list: core.List
	append(&list, m)
	text := core.yaml_dump_section("locks", list)
	testing.expect_value(t, text, "locks:\n- target: orders.Receipt.formatted\n  via_pattern: true\n  reason: 'a: b # not a comment'\n")
	v, err := core.yaml_parse(text)
	testing.expect_value(t, err, "")
	locks, _ := core.map_get(core.as_map(v), "locks")
	entry := core.as_map(locks.(core.List)[0])
	testing.expect_value(t, core.get_str(entry, "reason"), "a: b # not a comment")
	testing.expect_value(t, core.get_bool(entry, "via_pattern"), true)
}

@(test)
keys_match_the_python_tool :: proc(t: ^testing.T) {
	// The library allocates into an arena, as the CLI and the MCP server use it.
	context.allocator = context.temp_allocator
	// From `cdec check` on examples/csharp_demo with the Python tool.
	testing.expect_value(t, core.make_key("enforce", "no-instantiation", "Orders.Order", "Place->Cart"), "F-6EAFACB5")
	testing.expect_value(t, core.normalize_key("f6eafacb5"), "F-6EAFACB5")
}
