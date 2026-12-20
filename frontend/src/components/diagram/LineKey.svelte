<script lang="ts">
  // A sample of each line of the class diagram, with its meaning (`lib/lines.ts`).
  import {
    LINE_COLOR,
    LINE_HINT,
    LINE_KINDS,
    LINE_LABEL,
    LINE_WIDTH,
    USES_DASH,
    type LineKind,
  } from "../../lib/lines";

  // `row`: the samples side by side, for the strip under a walkthrough diagram.
  let { kinds = LINE_KINDS, row = false }: { kinds?: readonly LineKind[]; row?: boolean } = $props();
</script>

<ul class="lines" class:row>
  {#each LINE_KINDS.filter((k) => kinds.includes(k)) as k (k)}
    <li title={LINE_HINT[k]}>
      <svg width="34" height="12" viewBox="0 0 34 12" aria-hidden="true">
        <!-- Each tip is on the right, at the class that the other one depends on. -->
        <line
          x1="1"
          y1="6"
          x2={k === "inherits" ? 24 : 31}
          y2="6"
          stroke={LINE_COLOR[k]}
          stroke-width={LINE_WIDTH[k]}
          stroke-dasharray={k === "uses" ? USES_DASH : undefined}
        />
        {#if k === "inherits"}
          <path d="M33,6 L24,1.5 L24,10.5 z" fill="#ffffff" stroke={LINE_COLOR[k]} stroke-width="1" />
        {:else}
          <path d="M27,2.5 L32,6 L27,9.5" fill="none" stroke={LINE_COLOR[k]} stroke-width="1.2" />
        {/if}
      </svg>
      <span>{LINE_LABEL[k]}</span>
    </li>
  {/each}
</ul>

<style>
  .lines {
    list-style: none;
    margin: 0;
    padding: 0.3rem 0.5rem;
    display: flex;
    flex-direction: column;
    gap: 0.2rem;
  }
  .lines.row {
    flex-direction: row;
    gap: 1.2rem;
  }
  li {
    display: flex;
    align-items: center;
    gap: 0.4rem;
    white-space: nowrap;
  }
</style>
