// No-op architectural-rule attributes for code-constraints.
//
// Reference these to tag classes and methods with architectural constraints.
// They do nothing at runtime — they exist so tagged code compiles, and so the
// UML parser can recognise the tags (it only treats an attribute as a rule when
// the file has `using CodeConstraints.Rules;`). Enforcement happens out-of-band via
// `cdec check` (drift) and `cdec enforce` (implementation conformance).
//
//     using CodeConstraints.Rules;
//
//     [Sealed]
//     [Layer("domain")]
//     public class Order { }
//
//     public class OrderService {
//         [NoInstantiation(Allow = new[] { "List", "Dictionary" })]
//         public decimal Total() => 0m;
//     }

using System;

namespace CodeConstraints.Rules
{
    /// <summary>
    /// Forbid constructing objects in the tagged class/method body.
    /// <c>Allow</c> lists type names that may still be instantiated (e.g.
    /// collections like "List", "Dictionary").
    /// </summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Method)]
    public sealed class NoInstantiationAttribute : Attribute
    {
        public string[] Allow { get; set; } = Array.Empty<string>();
    }

    /// <summary>
    /// Declare the tagged method free of side effects. <c>Allow</c> carves out
    /// permitted lanes. Checked by effect inference when <c>tag-conformance</c>
    /// runs with <c>analysis: effects</c>.
    /// </summary>
    [AttributeUsage(AttributeTargets.Method)]
    public sealed class NoSideEffectsAttribute : Attribute
    {
        public string[] Allow { get; set; } = Array.Empty<string>();
    }

    /// <summary>
    /// Mark the tagged class/method as the designated factory for the types in
    /// <c>Creates</c>; constructing those types anywhere else is forbidden.
    /// </summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Method)]
    public sealed class FactoryAttribute : Attribute
    {
        public string[] Creates { get; set; } = Array.Empty<string>();
    }

    /// <summary>
    /// Assign the class to an architectural layer, e.g. <c>[Layer("domain")]</c>.
    /// </summary>
    [AttributeUsage(AttributeTargets.Class)]
    public sealed class LayerAttribute : Attribute
    {
        public LayerAttribute(string name) { Name = name; }
        public string Name { get; }
    }

    /// <summary>
    /// Freeze the tagged declaration's implementation. Its normalised syntax
    /// tree is digested into <c>.cdec/locks.yaml</c> by <c>cdec lock set</c>;
    /// any later semantic change — or removal of this attribute — fails
    /// <c>cdec lock check</c>. Reformatting, moving the member, and comment
    /// edits are ignored, because the digest comes from the AST, not the text.
    /// <c>Reason</c> and <c>Owner</c> are recorded in the lockfile.
    /// </summary>
    [AttributeUsage(
        AttributeTargets.Class | AttributeTargets.Struct | AttributeTargets.Interface
        | AttributeTargets.Method | AttributeTargets.Constructor | AttributeTargets.Property)]
    public sealed class LockedAttribute : Attribute
    {
        public string Reason { get; set; } = "";
        public string Owner { get; set; } = "";
    }

    /// <summary>
    /// Forbid subclassing the tagged class.
    /// </summary>
    [AttributeUsage(AttributeTargets.Class)]
    public sealed class SealedAttribute : Attribute { }

    /// <summary>
    /// Forbid reassigning the tagged class's fields after construction.
    /// </summary>
    [AttributeUsage(AttributeTargets.Class)]
    public sealed class ImmutableAttribute : Attribute { }

    /// <summary>
    /// Forbid the tagged class from holding state. <c>Mode</c>: "strict" (the
    /// default: no fields or properties), "constants" (<c>const</c> and
    /// <c>static readonly</c> only) or "init" (set in the constructor, then never
    /// changed). <c>Deep = true</c> also requires every held object to be
    /// stateless; <c>Allow</c> lists the types deep mode trusts without proof.
    /// </summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Struct)]
    public sealed class StatelessAttribute : Attribute
    {
        public string Mode { get; set; } = "strict";
        public bool Deep { get; set; }
        public string[] Allow { get; set; } = Array.Empty<string>();
    }

    // ---- behavioural tags (effects engine) ---------------------------------
    // Effect kinds: R (read a resource), W (write), M (mutate state),
    // E (emit a message), N (non-determinism: clocks, randomness).

    /// <summary>
    /// No effects at all, and no unresolved calls. Note: this is
    /// <c>CodeConstraints.Rules.Pure</c>, not
    /// <c>System.Diagnostics.Contracts.Pure</c>; qualify it if both are imported.
    /// </summary>
    [AttributeUsage(AttributeTargets.Method | AttributeTargets.Property)]
    public sealed class PureAttribute : Attribute { }

    /// <summary>
    /// The declared effect signature. The inferred signature must match: an
    /// undeclared effect, or a listed lane that is never touched, fails
    /// <c>cdec check</c>. Lanes are globs.
    /// </summary>
    [AttributeUsage(AttributeTargets.Method | AttributeTargets.Property)]
    public sealed class EffectsAttribute : Attribute
    {
        public string[] Reads { get; set; } = Array.Empty<string>();
        public string[] Writes { get; set; } = Array.Empty<string>();
        public string[] Emits { get; set; } = Array.Empty<string>();
        public bool Nondeterministic { get; set; }
    }

    /// <summary>
    /// A function to watch, such as the main game loop or a request handler.
    /// cdec draws its execution spine and its sequence diagram, lists it first
    /// on the Behaviour page of <c>cdec ui</c>, and records it in every snapshot,
    /// so its evolution can be compared across versions and plans.
    /// <c>Allow</c> lists the only lanes the function may touch, directly or
    /// through any callee (globs); <c>Forbid</c> lists the hazards it must not
    /// show (e.g. "exposure", "dual_write"); <c>Locked</c> freezes its shape:
    /// any added, removed or changed step fails rule <c>spine-lock</c> until
    /// <c>cdec check -A spines --target ... --force</c> accepts it.
    /// <code>
    /// [Spine(Name = "Game loop", Allow = new[] { "Game.World.*", "render" },
    ///        Forbid = new[] { "exposure" }, Locked = true)]
    /// public void Tick(float dt) { ... }
    /// </code>
    /// </summary>
    [AttributeUsage(AttributeTargets.Method | AttributeTargets.Constructor)]
    public sealed class SpineAttribute : Attribute
    {
        public string Name { get; set; } = "";
        public string[] Allow { get; set; } = Array.Empty<string>();
        public string[] Forbid { get; set; } = Array.Empty<string>();
        public bool Locked { get; set; }
    }

    /// <summary>The execution context the code runs in, e.g. <c>[Context("simulation")]</c>.</summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Struct | AttributeTargets.Method)]
    public sealed class ContextAttribute : Attribute
    {
        public ContextAttribute(string name) { Name = name; }
        public string Name { get; }
    }

    /// <summary>How many instances run at once: "1", "N" or "?".</summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Struct | AttributeTargets.Method)]
    public sealed class MultiplicityAttribute : Attribute
    {
        public MultiplicityAttribute(string value) { Value = value; }
        public string Value { get; }
    }

    /// <summary>Declared data ownership: only this type writes the lane.</summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Struct, AllowMultiple = true)]
    public sealed class OwnsAttribute : Attribute
    {
        public OwnsAttribute(string lane) { Lane = lane; }
        public string Lane { get; }
    }

    /// <summary>Fields that must change together, e.g. <c>[Invariant("Total == Items.Sum()")]</c>.</summary>
    [AttributeUsage(AttributeTargets.Class | AttributeTargets.Struct, AllowMultiple = true)]
    public sealed class InvariantAttribute : Attribute
    {
        public InvariantAttribute(string expr) { Expr = expr; }
        public string Expr { get; }
    }
}
