<script lang="ts">
  // The "?" next to a layer control: what a layer is, how cdec uses it, and
  // why a design has layers. One text for the Visibility card and the class list.
  import { openLayers } from "../../lib/state/layers.svelte";
  import { openWizard } from "../journey/wizards.svelte";
  import Modal from "../editor/Modal.svelte";

  let open = $state(false);

  const TAGS: [string, string][] = [
    ["Python", '@layer("domain")'],
    ["C#", '[Layer("domain")]'],
    ["Julia", '@layer "domain"'],
    ["Lua", '---@cdec layer("domain")'],
    ["Odin", '//@cdec layer("domain")'],
  ];
</script>

<button
  type="button"
  class="help"
  aria-label="What are layers?"
  title="What are layers?"
  onclick={(e) => {
    e.stopPropagation();
    open = true;
  }}>?</button
>

<Modal {open} title="Layers" width="560px" onclose={() => (open = false)}>
  <div class="text">
    <p>
      A <strong>layer</strong> is a horizontal slice of the architecture: a group of classes with
      one job. A usual set is <code>ui</code>, <code>application</code>, <code>domain</code> and
      <code>infrastructure</code>. A layer is larger than a package: it can hold classes of many
      packages.
    </p>

    <h3>How a class gets a layer</h3>
    <p>Put the <code>layer</code> tag on the class in the code. The tag does nothing when the code runs.</p>
    <table>
      <tbody>
        {#each TAGS as [lang, tag] (lang)}
          <tr><th>{lang}</th><td><code>{tag}</code></td></tr>
        {/each}
      </tbody>
    </table>

    <h3>What cdec does with layers</h3>
    <ul>
      <li>
        The rule <code>layer-dependencies</code> in <code>rules.yaml</code> lists the layers that each
        layer may use. <code>cdec check</code> fails when a class uses a class of a layer that is not
        on that list.
      </li>
      <li>
        On the class diagram, <strong>Group by: Layer</strong> draws one box (Node) or one frame
        (Area) for each layer.
      </li>
      <li>
        The <strong>Layers</strong> list of the side panel shows and hides a layer with one click.
        <strong>only</strong> shows one layer alone.
      </li>
    </ul>

    <h3>Sub-layers</h3>
    <p>
      A dot in the name makes a <strong>sub-layer</strong>: <code>@layer("domain.billing")</code> is
      in <code>domain</code>. The depth has no limit, but one sub-level is usually enough and two is
      a lot.
    </p>
    <ul>
      <li>
        A sub-layer with no row in <code>layer-dependencies</code> follows the row of its layer. Give
        it a row of its own when it needs a stricter rule, for example
        <code>domain.billing: [domain.shared]</code>.
      </li>
      <li>A reference inside the layer of the row is always allowed.</li>
      <li>A listed layer also allows its sub-layers: <code>[domain]</code> allows <code>domain.billing</code>.</li>
      <li>In Area mode, a sub-layer is a frame inside the frame of its layer.</li>
    </ul>

    <h3>Why a design has layers</h3>
    <ul>
      <li>
        The dependencies go one way, for example from the user interface to the domain. A change in the
        user interface or in the database then does not change the business rules.
      </li>
      <li>A diagram of hundreds of classes becomes four or five boxes that a person can read.</li>
      <li>A reviewer sees at once when a plan adds a dependency in the wrong direction.</li>
      <li>A coding agent gets a rule that it can check before it ends a turn.</li>
    </ul>
    <p class="muted">
      Start with few layers. Give each layer a short name, and write down what belongs in it.
    </p>
  </div>
  {#snippet footer()}
    <button
      onclick={() => {
        open = false;
        openWizard({ kind: "tag", tag: "layer" });
      }}>Put a layer on a class…</button
    >
    <button
      onclick={() => {
        open = false;
        openLayers(null);
      }}>Show the layer rules</button
    >
    <button class="primary" onclick={() => (open = false)}>Close</button>
  {/snippet}
</Modal>

<style>
  .help {
    width: 1.1rem;
    height: 1.1rem;
    padding: 0;
    border-radius: 50%;
    border: 1px solid var(--border, #cbd5e1);
    background: var(--surface, #fff);
    color: var(--muted, #64748b);
    font-size: 0.7rem;
    font-weight: 700;
    line-height: 1;
    cursor: pointer;
    flex: none;
  }
  .help:hover {
    color: var(--accent, #2563eb);
    border-color: var(--accent, #2563eb);
  }
  .text {
    font-size: 0.88rem;
    line-height: 1.45;
  }
  h3 {
    font-size: 0.9rem;
    margin: 0.9rem 0 0.3rem;
  }
  ul {
    margin: 0.2rem 0;
    padding-left: 1.2rem;
  }
  li {
    margin: 0.2rem 0;
  }
  table {
    border-collapse: collapse;
  }
  th {
    text-align: left;
    font-weight: 500;
    padding: 0.1rem 0.8rem 0.1rem 0;
    color: var(--muted, #64748b);
  }
  .muted {
    color: var(--muted, #64748b);
  }
</style>
