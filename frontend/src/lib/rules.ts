// Presentation map for architectural-rule tags — the frontend twin of the
// backend catalog in `src/code_constraints/core/rules.py`. Keep ids in sync with that file.

import type { ClassGraphRule } from "./api";

export interface RulePresentation {
  label: string; // short badge text
  color: string; // badge background
  summary: string; // tooltip line
}

const PRESENTATION: Record<string, RulePresentation> = {
  "no-instantiation": {
    label: "no-new",
    color: "#b45309",
    summary: "May not construct objects (except types in `allow`).",
  },
  "no-side-effects": {
    label: "pure",
    color: "#0e7490",
    summary: "Must be free of side effects.",
  },
  sealed: {
    label: "sealed",
    color: "#6d28d9",
    summary: "May not be subclassed.",
  },
  immutable: {
    label: "immut",
    color: "#0f766e",
    summary: "Fields may not be reassigned after construction.",
  },
  factory: {
    label: "factory",
    color: "#9d174d",
    summary: "Designated constructor of the types in `creates`.",
  },
  layer: {
    label: "layer",
    color: "#1d4ed8",
    summary: "Assigns the class to an architectural layer.",
  },
  spine: {
    label: "spine",
    color: "#7c3aed",
    summary:
      "A watched function: its spine and sequence diagram are drawn and recorded in every snapshot. Right-click it for its spine.",
  },
  pure: {
    label: "pure",
    color: "#0e7490",
    summary: "No effects at all, and no unresolved calls.",
  },
  effects: {
    label: "effects",
    color: "#0369a1",
    summary: "The declared effect signature; the inferred one must match.",
  },
  locked: {
    label: "locked",
    color: "#a16207",
    summary:
      "Implementation is frozen — any semantic change fails `cdec lock check` until re-baselined.",
  },
};

const FALLBACK: RulePresentation = {
  label: "rule",
  color: "#475569",
  summary: "",
};

export function rulePresentation(id: string): RulePresentation {
  return PRESENTATION[id] ?? { ...FALLBACK, label: id };
}

/** The layer name carried by a `@layer("name")` tag, with quotes stripped.
 *  `args[0]` holds raw source text, so C# yields `"controller"` with quotes. */
export function layerName(rule: ClassGraphRule): string {
  const raw = rule.args[0] ?? "";
  return raw.replace(/^['"]|['"]$/g, "");
}

/** Badge text. The layer badge reads `layer: <name>`; everything else uses the
 *  short presentation label. */
export function ruleBadgeLabel(rule: ClassGraphRule): string {
  if (rule.name === "layer") {
    const name = layerName(rule);
    return name ? `layer: ${name}` : "layer";
  }
  return rulePresentation(rule.name).label;
}

/** Human-readable params string, e.g. `("domain")` or `(allow=['list'])`. */
export function ruleParams(rule: ClassGraphRule): string {
  const parts: string[] = [];
  for (const a of rule.args) parts.push(a);
  for (const [k, v] of Object.entries(rule.kwargs)) parts.push(`${k}=${v}`);
  return parts.length ? `(${parts.join(", ")})` : "";
}

/** The colour of a badge whose trait is declared twice with different options. */
export const CONFLICT_COLOR = "#dc2626";

/** A badge's background: the trait's colour, or the conflict colour. */
export function badgeColor(rule: ClassGraphRule): string {
  return rule.conflict ? CONFLICT_COLOR : rulePresentation(rule.name).color;
}

/** The mark after a badge: `⚙` when rules.yaml declares the trait, `⚙+`
 *  when the code and rules.yaml both do, nothing for the code alone. */
export function originMark(rule: ClassGraphRule): string {
  if (rule.source === "yaml") return "⚙";
  if (rule.source === "both") return "⚙+";
  return "";
}

/** One line per place that declares the trait. */
export function originLines(rule: ClassGraphRule): string[] {
  const origins = rule.origins?.length ? rule.origins : ["code"];
  return origins.map((o) => {
    if (o === "code") return "declared in the code";
    if (o.startsWith("rule:")) return `declared by rule '${o.slice("rule:".length)}'`;
    return `declared in .cdec/rules.yaml (${o.replace(/^rules\.yaml#/, "")})`;
  });
}

/** Full tooltip text for a rule badge: name, params, the summary line, where
 *  it is declared, and whether it is in conflict. */
export function ruleTooltip(rule: ClassGraphRule): string {
  const p = rulePresentation(rule.name);
  const params = ruleParams(rule);
  const head = `@${rule.name}${params}`;
  const lines = [p.summary ? `${head} — ${p.summary}` : head, ...originLines(rule)];
  if (rule.conflict) {
    lines.push("In conflict with another declaration — click to see both. cdec will not choose.");
  }
  return lines.join("\n");
}
