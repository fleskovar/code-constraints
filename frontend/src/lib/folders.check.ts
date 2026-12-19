// Self-check: node src/lib/folders.check.ts
import assert from "node:assert/strict";
import { relativeTo, suggestName } from "./folders.ts";

assert.equal(relativeTo("C:\\work\\shop\\src\\code", "c:/work/shop"), "src/code");
assert.equal(relativeTo("C:/work/shop/", "C:/work/shop"), ".");
assert.equal(relativeTo("C:/work/shopping", "C:/work/shop"), "C:/work/shopping");
assert.equal(relativeTo("C:/work", "C:/"), "work");
assert.equal(relativeTo("/a/B", "/a/b"), "/a/B"); // Linux: case matters
assert.equal(relativeTo("/a/b/c", "/a/b"), "c");

assert.equal(suggestName(["services/billing/src"], []), "billing");
assert.equal(suggestName(["src"], []), "");
assert.equal(suggestName(["web client"], []), "web-client");
assert.equal(suggestName(["Editor/src"], ["editor"]), "");
assert.equal(suggestName([], []), "");
console.log("folders: ok");
