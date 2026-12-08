// No-op constraint-tag decorators for code-constraints (TypeScript).
//
// Import these to tag classes and methods. They do nothing at runtime: they
// exist so tagged code compiles, and so cdec can recognise the tags. cdec only
// counts a decorator as a tag when its name was imported from a module named
// `cdec-rules` (or `cdec_rules`), so a decorator of your own with the same name
// is never misread. They work with standard (TC39) decorators and with
// `experimentalDecorators`, bare (`@pure`) or called (`@spine({ ... })`).
//
//     import { spine, pure, sealed } from "./cdec-rules";
//
//     @sealed
//     export class Game {
//       @spine({ name: "Game loop", allow: ["world.*", "render"], forbid: ["exposure"], locked: true })
//       tick(dt: number): void { ... }
//
//       @pure
//       score(): number { ... }
//     }
//
// A free function cannot carry a decorator in TypeScript. Tag it with an
// annotation comment on the line directly above, as in Lua and Odin:
//
//     //@cdec spine(name = "Request loop", forbid = ["exposure"])
//     export async function serve(req: Request) { ... }
//
// Enforcement happens out of band: `cdec check` (rule `tag-conformance` and the
// behavioural rules) and `cdec enforce`.

/* eslint-disable @typescript-eslint/no-explicit-any */

// Used bare (`@pure`), a decorator receives its target; called
// (`@spine({ ... })`), it receives options and returns the decorator. Both
// leave the target unchanged.
function tag(...args: any[]): any {
  const bare = typeof args[0] === "function" || args.length >= 2;
  return bare ? undefined : (..._target: any[]): any => undefined;
}

// ---- structural tags -------------------------------------------------------

/** Forbid constructing objects in the class or method body, except the types in `allow`. */
export const no_instantiation: (options?: { allow?: string[] }) => any = tag;
/** Mark the class or method as the designated factory of the types in `creates`. */
export const factory: (options?: { creates?: string[] }) => any = tag;
/** Forbid subclassing the class. */
export const sealed: any = tag;
/** Forbid reassigning the class's fields after construction. */
export const immutable: any = tag;
/**
 * Forbid the class from holding state. `mode`: "strict" (the default: no fields),
 * "constants" (`static readonly` only) or "init" (`readonly` fields set in the
 * constructor, then never changed). `deep: true` also requires every held object
 * to be stateless; `allow` lists the types deep mode trusts without proof.
 */
export const stateless: any = tag;
/** Put the class in an architectural layer, e.g. `@layer("domain")`. */
export const layer: (name: string) => any = tag;
/** Freeze the implementation (`cdec lock`). */
export const locked: (options?: { reason?: string; owner?: string }) => any = tag;

// ---- behavioural tags (effects engine) ---------------------------------------
// Effect kinds: R (read a resource), W (write), M (mutate state), E (emit a
// message), N (non-determinism: clocks, randomness).

/** Free of side effects, except the lanes in `allow`. */
export const no_side_effects: (options?: { allow?: string[] }) => any = tag;
/** No effects at all, and no unresolved calls. */
export const pure: any = tag;
/** The declared effect signature; the inferred one must match. Lanes are globs. */
export const effects: (options: {
  reads?: string[];
  writes?: string[];
  emits?: string[];
  nondeterministic?: boolean;
}) => any = tag;
/**
 * A function to watch, such as the main loop or a request handler. cdec draws
 * its execution spine, lists it first on the Behaviour page of `cdec ui`, and
 * records it in every snapshot, so its evolution can be compared across
 * versions and plans. `allow`: the only lanes it may touch (globs), directly or
 * through any callee. `forbid`: hazards it must not show (e.g. "exposure").
 * `locked`: freeze its shape; a change fails rule `spine-lock` until
 * `cdec check -A spines --target ... --force` accepts it.
 */
export const spine: (options?: {
  name?: string;
  allow?: string[];
  forbid?: string[];
  locked?: boolean;
}) => any = tag;
/** The execution context the code runs in, e.g. `@context("simulation")`. */
export const context: (name: string) => any = tag;
/** How many instances run at once: "1", "N" or "?". */
export const multiplicity: (value: "1" | "N" | "?") => any = tag;
/** Declared data ownership: only this class writes the lane. */
export const owns: (lane: string) => any = tag;
/** Fields that must change together, e.g. `@invariant("total == sum(items)")`. */
export const invariant: (expr: string) => any = tag;
