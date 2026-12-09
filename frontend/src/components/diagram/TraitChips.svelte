<script lang="ts">
  // The traits of a lifeline, function or component, as small badges: the same
  // colours, origin marks (⚙ rules.yaml, ⚙+ both) and conflict colour as the
  // badges of the class diagram.
  import type { ClassGraphRule } from "../../lib/api";
  import { badgeColor, originMark, ruleBadgeLabel, ruleTooltip } from "../../lib/rules";

  let { traits = [] }: { traits?: ClassGraphRule[] } = $props();
</script>

{#if traits.length}
  <span class="trait-chips">
    {#each traits as t, i (i + "|" + t.name)}
      <span
        class="trait-chip"
        class:conflict={t.conflict}
        style="background:{badgeColor(t)}"
        title={ruleTooltip(t).replace("click to see both", "open the class diagram to see both")}
        >{ruleBadgeLabel(t)}{#if originMark(t)}<span class="mark">{originMark(t)}</span>{/if}</span
      >
    {/each}
  </span>
{/if}

<style>
  .trait-chips {
    display: inline-flex;
    flex-wrap: wrap;
    gap: 2px;
    vertical-align: middle;
  }
  .trait-chip {
    color: #fff;
    font-size: 9px;
    line-height: 1.3;
    padding: 0 4px;
    border-radius: 3px;
    cursor: help;
    white-space: nowrap;
  }
  .trait-chip.conflict {
    outline: 1px solid #7f1d1d;
  }
  .mark {
    margin-left: 2px;
    opacity: 0.9;
  }
</style>
