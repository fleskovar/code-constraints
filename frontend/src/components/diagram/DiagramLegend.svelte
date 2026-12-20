<script lang="ts">
  import { KIND_ORDER, KIND_PRESENTATION } from "../../lib/kinds";
  import { diagramState, toggleLegend } from "../../lib/state/diagram.svelte";
  import { CONFLICT_COLOR } from "../../lib/rules";
  import LineKey from "./LineKey.svelte";

  // Don't let clicks on the legend pan the canvas.
  function stop(e: Event) {
    e.stopPropagation();
  }
</script>

<div class="legend" onpointerdown={stop} role="presentation">
  {#if diagramState.legendOpen}
    <div class="head">
      <span class="title">Lines</span>
      <button
        type="button"
        class="toggle"
        title="Hide legend"
        onclick={toggleLegend}>✕</button
      >
    </div>
    <LineKey />
    <div class="head sub"><span class="title">Kinds</span></div>
    <ul>
      {#each KIND_ORDER as k (k)}
        <li>
          <span class="swatch" style="background:{KIND_PRESENTATION[k].color}"></span>
          <span class="label">{KIND_PRESENTATION[k].label}</span>
        </li>
      {/each}
    </ul>
    <div class="head sub"><span class="title">Traits</span></div>
    <ul>
      <li title="The tag is written in the code.">
        <span class="chip">trait</span><span class="label">in the code</span>
      </li>
      <li title="A traits: entry or a rule in .cdec/rules.yaml gives it.">
        <span class="chip">trait<span class="mark">⚙</span></span><span class="label">in .cdec/rules.yaml</span>
      </li>
      <li title="The code and .cdec/rules.yaml both declare it, the same way.">
        <span class="chip">trait<span class="mark">⚙+</span></span><span class="label">in both</span>
      </li>
      <li title="Declared twice with different options. Click the badge to see both; cdec will not choose.">
        <span class="chip" style="background:{CONFLICT_COLOR}">trait</span><span class="label">conflict — click it</span>
      </li>
    </ul>
  {:else}
    <button
      type="button"
      class="pill"
      title="Show kind legend"
      onclick={toggleLegend}>Legend ▸</button
    >
  {/if}
</div>

<style>
  .legend {
    position: absolute;
    left: 12px;
    bottom: 12px;
    z-index: 5;
    background: rgba(255, 255, 255, 0.95);
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 6px;
    box-shadow: 0 1px 3px rgba(0, 0, 0, 0.12);
    font-size: 0.75rem;
    color: var(--fg, #1a1a1a);
    user-select: none;
  }
  .head {
    display: flex;
    align-items: center;
    justify-content: space-between;
    gap: 0.5rem;
    padding: 0.3rem 0.5rem;
    border-bottom: 1px solid var(--border, #e5e7eb);
  }
  .title {
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.05em;
    font-size: 0.65rem;
    color: var(--muted, #6b7280);
  }
  .toggle {
    background: transparent;
    border: none;
    cursor: pointer;
    color: var(--muted, #6b7280);
    font-size: 0.8rem;
    line-height: 1;
    padding: 0;
  }
  .toggle:hover {
    color: var(--fg, #1a1a1a);
  }
  ul {
    list-style: none;
    margin: 0;
    padding: 0.4rem 0.5rem;
    display: flex;
    flex-direction: column;
    gap: 0.25rem;
  }
  li {
    display: flex;
    align-items: center;
    gap: 0.4rem;
  }
  .swatch {
    width: 0.8rem;
    height: 0.8rem;
    border-radius: 3px;
    flex-shrink: 0;
  }
  .head.sub {
    border-top: 1px solid var(--border, #e5e7eb);
  }
  .chip {
    background: #475569;
    color: #fff;
    font-size: 9px;
    padding: 0 4px;
    border-radius: 3px;
    flex-shrink: 0;
  }
  .mark {
    margin-left: 2px;
  }
  .pill {
    background: transparent;
    border: none;
    cursor: pointer;
    padding: 0.3rem 0.6rem;
    font-size: 0.75rem;
    color: var(--fg, #1a1a1a);
    font-weight: 500;
  }
  .pill:hover {
    color: var(--accent, #2563eb);
  }
</style>
