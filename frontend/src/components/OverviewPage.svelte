<script lang="ts">
  // A project with several codebases: one row for each, with its size and the
  // result of its check. The rows fill in one at a time, because each one
  // parses the code.
  import "./journey/journey.css";
  import { api, LANG_LABELS, type CodebaseInfo, type StartInfo } from "../lib/api";
  import { count } from "./journey/text";

  let {
    site,
    onOpen,
    onAdd,
  }: {
    site: StartInfo;
    onOpen: (codebase: CodebaseInfo, page: "guide" | "checks") => void;
    onAdd: () => void;
  } = $props();

  interface Result {
    classes?: number;
    errors?: number;
    warnings?: number;
    passed?: boolean;
    rules?: number;
    error?: string;
  }
  let results = $state<Record<string, Result>>({});

  $effect(() => {
    const rows = site.codebases;
    results = {};
    let stale = false;
    void (async () => {
      for (const row of rows) {
        const result: Result = {};
        try {
          if (row.error) throw new Error(row.error);
          const project = await api.registerProject(row.path, row.lang || "python", row.name);
          const graph = await api.classGraph((await api.parse(project.id)).id);
          if (stale) return;
          result.classes = graph.nodes.filter((n) => n.kind !== "external").length;
          results[row.name] = { ...result };
          const run = await api.runCheck(project.id, {
            subject: "code",
            baseline: "reference",
            fail_on: "error",
            rules_files: [],
            bypass_locks: false,
            bypass_reason: "",
          });
          result.passed = run.passed;
          result.rules = run.rules.filter((rule) => rule.severity !== "off").length;
          result.errors = run.report.summary.errors;
          result.warnings = run.report.summary.warnings;
        } catch (e) {
          result.error = (e as Error).message;
        }
        if (stale) return;
        results[row.name] = result;
      }
    })();
    return () => (stale = true);
  });
</script>

<div class="jy overview">
  <div class="row head">
    <div class="grow">
      <h1>{count(site.codebases.length, "codebase")}</h1>
      <p class="muted"><code>{site.root}</code></p>
    </div>
    <button onclick={onAdd}>Add a codebase…</button>
  </div>

  {#if site.error}
    <p class="error" role="alert">{site.error}</p>
    <p class="muted">Correct <code>.cdec/project.yaml</code>, then load this page again.</p>
  {/if}

  <ul>
    {#each site.codebases as c (c.name)}
      {@const r = results[c.name]}
      <li class="card">
        <div class="grow">
          <div class="row">
            <button class="name" onclick={() => onOpen(c, "guide")}>{c.name || "main"}</button>
            {#if c.lang}<span class="badge">{LANG_LABELS[c.lang]}</span>{/if}
            {#if r?.classes !== undefined}
              <span class="badge">{count(r.classes, "class", "classes")}</span>
            {/if}
          </div>
          <p class="folders">
            {#each c.folders as folder (folder)}<code>{folder}</code>{/each}
          </p>
          {#if r?.error}<p class="error">{r.error}</p>{/if}
        </div>
        <div class="check">
          {#if r?.rules === 0}
            <!-- A check with no rule must not look like one that passed. -->
            <span class="badge">No rules yet</span>
          {:else if r?.passed !== undefined}
            <span class="badge" class:good={r.passed} class:bad={!r.passed}>
              {r.passed ? "Check passes" : count(r.errors ?? 0, "error")}
            </span>
            {#if r.warnings}<span class="badge warn">{count(r.warnings, "warning")}</span>{/if}
          {:else if !r?.error}
            <span class="muted">Checking…</span>
          {/if}
        </div>
        <button onclick={() => onOpen(c, "checks")}>Open the check</button>
        <button class="primary" onclick={() => onOpen(c, "guide")}>Open</button>
      </li>
    {/each}
  </ul>
  <p class="muted">
    In a terminal, <code>cdec check</code> checks every codebase, and
    <code>cdec check --codebase NAME</code> checks one.
  </p>
</div>

<style>
  .overview {
    max-width: 62rem;
    margin: 0 auto;
    padding: 1.5rem 1.25rem 3rem;
    display: flex;
    flex-direction: column;
    gap: 1rem;
  }
  h1 {
    margin: 0;
    font-size: 1.4rem;
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0;
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  li {
    display: flex;
    align-items: center;
    gap: 0.75rem;
    flex-wrap: wrap;
  }
  .grow {
    flex: 1;
    min-width: 12rem;
  }
  .folders {
    display: flex;
    flex-wrap: wrap;
    gap: 0.3rem;
  }
  .jy .name {
    border: 0;
    background: none;
    padding: 0;
    font-size: 1.05rem;
    font-weight: 600;
    color: var(--accent);
  }
  .check {
    display: flex;
    gap: 0.3rem;
  }
</style>
