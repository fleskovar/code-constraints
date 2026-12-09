<script lang="ts">
  // The declarations of a trait that disagree, side by side, and what the user
  // can do. cdec will not choose: there is no button that changes anything.
  import Modal from "../editor/Modal.svelte";
  import { closeTraitConflict, traitConflictPanel } from "../../lib/state/traitConflict.svelte";
  import { CONFLICT_COLOR } from "../../lib/rules";

  function where(origin: string): string {
    if (origin === "code") return "In the code";
    if (origin.startsWith("rule:")) return `Rule '${origin.slice("rule:".length)}' in .cdec/rules.yaml`;
    return `.cdec/rules.yaml, ${origin.replace(/^rules\.yaml#/, "")}`;
  }
</script>

<Modal
  open={traitConflictPanel.open}
  title="Trait conflict"
  width="640px"
  onclose={closeTraitConflict}
>
  {#each traitConflictPanel.conflicts as c (c.element + "|" + c.tag)}
    <section class="conflict">
      <p class="head">
        <code>{c.element}</code> declares
        <span class="tag" style="background:{CONFLICT_COLOR}">{c.tag}</span>
        {c.declarations.length} times with different options.
      </p>
      <div class="sides">
        {#each c.declarations as d, i (i)}
          <div class="side">
            <div class="origin">{where(d.origin)}</div>
            <pre class="text">{d.text}</pre>
            <div class="loc">{d.file}{d.line ? `:${d.line}` : ""}</div>
          </div>
        {/each}
      </div>
      <p class="choose">cdec will not choose. Fix it yourself, then run the check again:</p>
      <ul class="choices">
        {#each c.choices as choice (choice)}<li>{choice}</li>{/each}
      </ul>
    </section>
  {/each}
</Modal>

<style>
  .conflict + .conflict {
    border-top: 1px solid #e5e7eb;
    margin-top: 0.75rem;
    padding-top: 0.75rem;
  }
  .head {
    margin: 0 0 0.6rem;
    font-size: 0.875rem;
  }
  .tag {
    color: #fff;
    font-size: 0.75rem;
    font-weight: 600;
    padding: 0.05rem 0.4rem;
    border-radius: 4px;
  }
  .sides {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
    gap: 0.6rem;
  }
  .side {
    border: 1px solid #fecaca;
    border-left: 4px solid #dc2626;
    border-radius: 4px;
    padding: 0.4rem 0.6rem;
    background: #fef2f2;
  }
  .origin {
    font-size: 0.75rem;
    font-weight: 600;
    color: #991b1b;
  }
  .text {
    margin: 0.3rem 0;
    font-size: 0.8rem;
    white-space: pre-wrap;
    word-break: break-word;
  }
  .loc {
    font-size: 0.75rem;
    color: var(--muted, #64748b);
    font-family: ui-monospace, monospace;
  }
  .choose {
    margin: 0.75rem 0 0.25rem;
    font-size: 0.85rem;
  }
  .choices {
    margin: 0;
    padding-left: 1.2rem;
    font-size: 0.85rem;
  }
</style>
