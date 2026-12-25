<script lang="ts">
  // The two questions about an asset: a new name, and "delete it?". One place for
  // the tree, the Library, the Project page and the Timeline (`assetActions`).
  import "./journey/journey.css";
  import { api, type ProjectInfo } from "../lib/api";
  import { assetActions, type Target } from "../lib/state/assetActions.svelte";
  import { assets } from "../lib/state/assets.svelte";
  import Modal from "./editor/Modal.svelte";
  import { projectChanged } from "./journey/wizards.svelte";
  import { count } from "./journey/text";

  let { project }: { project: ProjectInfo } = $props();

  const KINDS: Record<string, string> = { snapshot: "snapshot", proposal: "plan", view: "saved view", walkthrough: "walkthrough" };
  const split = (t: Target) => [t.ref.slice(0, t.ref.indexOf(":")), t.ref.slice(t.ref.indexOf(":") + 1)] as const;
  const kindOf = (t: Target) => KINDS[split(t)[0]] ?? "asset";

  let name = $state("");
  let busy = $state(false);
  let error = $state("");
  // One line for each asset that the server did not delete, with the reason.
  let refused = $state<string[]>([]);
  let kept: Target[] | null = null;

  $effect(() => {
    if (assetActions.rename) name = assetActions.rename.label;
    // The dialog itself keeps the assets that the server refused: their reasons stay.
    if (assetActions.remove && assetActions.remove === kept) return;
    if (assetActions.rename || assetActions.remove) {
      error = "";
      refused = [];
    }
  });

  async function rename(e: Event) {
    e.preventDefault();
    const t = assetActions.rename;
    const next = name.trim();
    if (!t || !next) return;
    if (next === t.label) return void (assetActions.rename = null);
    busy = true;
    error = "";
    try {
      const [kind, id] = split(t);
      if (kind === "snapshot") await api.renameSnapshot(project.id, id, next);
      else if (kind === "proposal") await api.changePlan(project.id, id, { title: next });
      else await api.saveView(project.id, id, { ...(await api.getView(project.id, id)), name: next });
      assetActions.rename = null;
      projectChanged(); // App reads the lists again
    } catch (x) {
      error = (x as Error).message;
    } finally {
      busy = false;
    }
  }

  async function remove() {
    const targets = assetActions.remove ?? [];
    busy = true;
    const reasons: string[] = [];
    const left: Target[] = [];
    for (const t of targets) {
      const [kind, id] = split(t);
      try {
        if (kind === "snapshot") await api.deleteSnapshot(project.id, id);
        else if (kind === "proposal") await api.deletePlan(project.id, id);
        else if (kind === "walkthrough") await api.deleteWalkthrough(project.id, id);
        else await api.deleteView(project.id, id);
      } catch (x) {
        left.push(t);
        reasons.push(`${t.label}: ${(x as Error).message}`);
      }
    }
    busy = false;
    // What the server keeps stays in the dialog, with the reason.
    assetActions.remove = left.length ? left : null;
    kept = assetActions.remove;
    refused = reasons;
    if (left.length < targets.length) projectChanged();
  }

  const targets = $derived(assetActions.remove ?? []);
  const one = $derived(targets.length === 1 ? targets[0] : null);
  const locked = $derived(
    targets.some((t) => assets.timeline?.plans.some((p) => p.ref === t.ref && p.locked)),
  );
</script>

<Modal
  open={assetActions.rename !== null}
  title={assetActions.rename ? `Rename the ${kindOf(assetActions.rename)}` : ""}
  width="440px"
  onclose={() => (assetActions.rename = null)}
>
  <form class="jy form" onsubmit={rename}>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <!-- svelte-ignore a11y_autofocus -->
    <input type="text" aria-label="The new name" autofocus maxlength="120" bind:value={name} onfocus={(e) => e.currentTarget.select()} />
    <p class="muted">A good name says what changed, for example “Before the billing split”.</p>
    <div class="row end">
      <button type="button" onclick={() => (assetActions.rename = null)}>Cancel</button>
      <button class="primary" type="submit" disabled={busy || !name.trim()}>Rename</button>
    </div>
  </form>
</Modal>

<Modal
  open={assetActions.remove !== null}
  title={one ? `Delete the ${kindOf(one)}?` : `Delete ${targets.length} assets?`}
  width="480px"
  onclose={() => (assetActions.remove = null)}
>
  <div class="jy form">
    {#if refused.length}
      <p class="error" role="alert">cdec did not delete {refused.length === 1 ? "this" : `these ${refused.length}`}:</p>
      <ul>{#each refused as r (r)}<li>{r}</li>{/each}</ul>
    {:else}
      <ul class="names">{#each targets as t (t.ref)}<li><strong>{t.label}</strong> <span class="muted">{kindOf(t)}</span></li>{/each}</ul>
      <p class="muted">
        The files in <code>.cdec/</code> go too. Your code does not change.{locked ? " The lock of the plan goes too. The goal stays." : ""}
      </p>
    {/if}
    <div class="row end">
      <button onclick={() => (assetActions.remove = null)}>{refused.length ? "Close" : "Cancel"}</button>
      {#if !refused.length}
        <button class="danger" disabled={busy} onclick={remove}>{busy ? "Deleting…" : "Delete"}</button>
      {/if}
    </div>
  </div>
</Modal>

<style>
  .form {
    display: flex;
    flex-direction: column;
    gap: 0.6rem;
  }
  .end {
    justify-content: flex-end;
  }
  ul {
    margin: 0;
    padding-left: 1.1rem;
    max-height: 14rem;
    overflow-y: auto;
    overflow-wrap: anywhere;
  }
</style>
