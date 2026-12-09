// Self-check for the trait origin and conflict helpers of lib/rules.ts.
// Run: node src/lib/rules.check.ts
import assert from "node:assert/strict";
import { CONFLICT_COLOR, badgeColor, originLines, originMark, ruleTooltip } from "./rules.ts";

const rule = (over: Record<string, unknown> = {}) => ({ name: "immutable", args: [], kwargs: {}, ...over });

// Code only (and payloads from before origins were sent): no mark.
assert.equal(originMark(rule()), "");
assert.equal(originMark(rule({ origins: ["code"], source: "code" })), "");
// rules.yaml only, and both.
assert.equal(originMark(rule({ origins: ["rules.yaml#traits[2]"], source: "yaml" })), "⚙");
assert.equal(originMark(rule({ origins: ["code", "rule:svc"], source: "both" })), "⚙+");

assert.deepEqual(originLines(rule({ origins: ["code", "rules.yaml#traits[2]", "rule:svc"], source: "both" })), [
  "declared in the code",
  "declared in .cdec/rules.yaml (traits[2])",
  "declared by rule 'svc'",
]);
assert.deepEqual(originLines(rule()), ["declared in the code"]);

const tip = ruleTooltip(rule({ origins: ["rules.yaml#traits[0]"], source: "yaml" }));
assert.ok(tip.startsWith("@immutable — "), tip);
assert.ok(tip.includes("\ndeclared in .cdec/rules.yaml (traits[0])"), tip);
assert.ok(!tip.includes("conflict"), tip);
const bad = ruleTooltip(rule({ origins: ["code"], source: "code", conflict: true }));
assert.ok(bad.includes("\nIn conflict with another declaration — click to see both. cdec will not choose."), bad);

assert.equal(badgeColor(rule({ conflict: true })), CONFLICT_COLOR);
assert.equal(badgeColor(rule()), "#0f766e");

console.log("rules.check.ts: ok");
