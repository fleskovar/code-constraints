// Self-check: node src/lib/nodeSize.check.ts
import assert from "node:assert/strict";
import { classSize, packageSize } from "./nodeSize.ts";

const six = (text: string) => text.length * 6;
const line = (text: string, badges: string[] = []) => ({ text, badges });
const size = (lists: ReturnType<typeof line>[][], badges: string[] = []) =>
  classSize({ name: "Step", tagged: false, badges, lists }, six);

// A small class has the smallest width, and a long line makes its box wider.
assert.equal(size([[line("x : int")]]).width, 180);
const long = "_states : CharacterStateTable<NpcState, NpcTickContext>";
assert.ok(size([[line(long)]]).width > six(long));
assert.ok(size([[line(long, ["locked"])]]).width > size([[line(long)]]).width);
assert.ok(size([], ["layer: game.character.npc", "stateless", "sealed"]).width > 180);

// Each line and each list adds height, and an empty list adds nothing.
const one = size([[line("a")]]).height;
assert.ok(size([[line("a"), line("b")]]).height > one);
assert.ok(size([[line("a")], [line("b")]]).height > one);
assert.equal(size([[line("a")], []]).height, one);

assert.ok(packageSize({ name: "States", parentQname: "GameEngineCore.Sim.Characters.Npc" }, six).width > 200);

console.log("nodeSize.check: ok");
