// Self-check for lib/links.ts. Run: node src/lib/links.check.ts
import assert from "node:assert/strict";
import { exploreLink, parseExplore, parseFrom, readingLink } from "./links.ts";

const where = { path: "C:\\game\\src", lang: "csharp", codebase: "" };

// A step of the live review, and of a saved walkthrough.
const live = new URLSearchParams(readingLink(where, { from: "review", step: 3 }));
assert.equal(live.get("path"), "C:\\game\\src");
assert.equal(live.get("review"), "1");
assert.equal(live.get("step"), "3");
const saved = new URLSearchParams(readingLink(where, { from: "walkthrough:20261220-npc", step: 2 }));
assert.equal(saved.get("walkthrough"), "20261220-npc");
assert.equal(saved.get("review"), null);

// The explore tab: the diagram, and the explanation that it came from. Both read back.
const ask = { diagram: "class", target: "", show: "proposal:p.json", against: "code", focus: ["g.A", "g.B.m"] };
const q = new URLSearchParams(exploreLink(where, ask, { from: "review", step: 3 }));
assert.deepEqual(parseExplore(q), ask);
assert.deepEqual(parseFrom(q), { from: "review", step: 3 });
assert.equal(q.get("lang"), "csharp");

// A behaviour diagram keeps its target; a missing model is the code.
const spine = parseExplore(new URLSearchParams(exploreLink(where, { ...ask, diagram: "spine", target: "A.run", show: "", focus: [] }, { from: "review", step: 1 })));
assert.equal(spine?.target, "A.run");
assert.equal(spine?.show, "code");

// A URL with no explore, or with a `from` that names nothing, has none.
assert.equal(parseExplore(new URLSearchParams("?path=x")), null);
assert.equal(parseFrom(new URLSearchParams("?from=elsewhere")), null);
assert.deepEqual(parseFrom(new URLSearchParams("?from=walkthrough:a&from_step=x")), { from: "walkthrough:a", step: 1 });
console.log("links: ok");
