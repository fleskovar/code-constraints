<script lang="ts">
  // One asset in a list: its name opens it, and the actions are always visible.
  import "./journey/journey.css";
  import type { Snippet } from "svelte";
  import { askRemove, askRename, canChange, canRemove } from "../lib/state/assetActions.svelte";
  import Icon, { type IconName } from "./journey/Icon.svelte";

  let {
    icon,
    assetRef = "",
    label,
    hint = "",
    meta = "",
    badge = "",
    tone = "",
    warn = "",
    onopen,
    actions,
    lead,
    children,
  }: {
    icon: IconName;
    /** The reference of the asset: with it, the row can rename and delete. */
    assetRef?: string;
    label: string;
    hint?: string;
    meta?: string;
    badge?: string;
    tone?: "" | "good" | "bad" | "goal" | "warn";
    /** A problem of the asset: an amber line below the name. */
    warn?: string;
    onopen: () => void;
    /** More buttons, before rename and delete. */
    actions?: Snippet;
    /** Before the icon: a checkbox, a chevron. */
    lead?: Snippet;
    /** Below the row: the diagrams of a model. */
    children?: Snippet;
  } = $props();
</script>

<li class="jy asset">
  <div class="line">
    {@render lead?.()}
    <button class="open" onclick={onopen} title={hint || label}>
      <Icon name={icon} size={15} />
      <span class="name">{label}</span>
      {#if badge}<span class="badge {tone}">{badge}</span>{/if}
      <span class="meta">{meta}</span>
    </button>
    {@render actions?.()}
    {#if canChange(assetRef)}
      <button class="icon" title="Rename" aria-label="Rename {label}" onclick={() => askRename({ ref: assetRef, label })}><Icon name="pencil" size={15} /></button>
    {/if}
    {#if canRemove(assetRef)}
      <button class="icon" title="Delete" aria-label="Delete {label}" onclick={() => askRemove([{ ref: assetRef, label }])}><Icon name="trash" size={15} /></button>
    {/if}
  </div>
  {#if warn}<p class="warnline">{warn}</p>{/if}
  {#if children}<div class="below">{@render children()}</div>{/if}
</li>

<style>
  .asset {
    list-style: none;
    border-top: 1px solid var(--border);
    padding: 0.2rem 0;
  }
  .asset:first-child {
    border-top: 0;
  }
  .line {
    display: flex;
    align-items: center;
    gap: 0.25rem;
  }
  .jy .open {
    flex: 1;
    min-width: 0;
    display: flex;
    align-items: center;
    gap: 0.5rem;
    border: 0;
    background: none;
    padding: 0.3rem 0.35rem;
    text-align: left;
  }
  .name {
    min-width: 0;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
    font-weight: 600;
  }
  .meta {
    margin-left: auto;
    color: var(--muted);
    font-size: 0.78rem;
    white-space: nowrap;
  }
  .warnline {
    margin: 0 0 0.2rem 2rem;
    font-size: 0.8rem;
    color: #b45309;
  }
  .below {
    margin: 0.2rem 0 0.4rem 2rem;
  }
</style>
