<script lang="ts">
  // The folders that hold the code. cdec analyzes them and nothing else.
  // Each step that reads the code can have its own folders (`scopes:` in
  // rules.yaml). The table shows the folders that each step reads now.
  import { api, type JourneyStatus, type ProjectInfo, type ScopeRow } from "../../lib/api";
  import FolderList from "../FolderList.svelte";
  import Modal from "../editor/Modal.svelte";
  import { openWizard } from "./wizards.svelte";

  let {
    project,
    status,
    onchange,
  }: {
    project: ProjectInfo;
    status: JourneyStatus;
    onchange: (next: JourneyStatus) => void;
  } = $props();

  // What each step does with its folder. Keep in step with `source_for` in the backend.
  const STEPS: Record<string, { label: string; text: string }> = {
    diagrams: {
      label: "Diagrams",
      text: "The diagrams of the code on the Diagrams page. Open in editor and Reveal find the files here.",
    },
    snapshots: {
      label: "Snapshots",
      text: "What Take a snapshot keeps for the timeline. Also the checkpoints, and Accept the code as the reference.",
    },
    proposals: {
      label: "Plans",
      text: "The code that a plan or a proposal is compared with. Green on its diagram is what this code must still build.",
    },
    check: {
      label: "Check",
      text: "What cdec check and the Checks page analyze: the rules, the constraint tags and the locks.",
    },
  };

  // The step that the dialog edits, and its folders before Save.
  let picking = $state<ScopeRow | null>(null);
  let draft = $state<string[]>([]);
  let busy = $state(false);
  let error = $state("");
  // The code folders changed in this session, so the old models have other names.
  let moved = $state(false);

  const code = $derived(status.scopes.find((r) => r.step === "source"));
  const steps = $derived(status.scopes.filter((r) => r.step !== "source"));
  const own = $derived(steps.filter((r) => r.own));
  const wholeProject = $derived(code?.folders.includes("."));
  const names = (folders: string[]) =>
    folders.map((f) => (f === "." ? "the whole project folder" : f));
  const row = (step: string) => status.scopes.find((r) => r.step === step);
  const same = (a?: ScopeRow, b?: ScopeRow) => a?.folders.join() === b?.folders.join();
  // Class names come from the folders, so these two must agree.
  const mismatch = $derived(!same(row("check"), row("snapshots")));

  function pick(r: ScopeRow) {
    picking = r;
    draft = [...r.folders];
  }

  async function set(step: string, folders: string[]) {
    error = "";
    busy = true;
    try {
      const before = code;
      const next = await api.setScope(project.id, step, folders);
      if (step === "source" && !same(next.scopes[0], before)) moved = true;
      picking = null;
      onchange(next);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<section class="card">
  <h2>Code folders</h2>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if code}
    <div class="row current">
      <span class="row">
        {#each names(code.folders) as folder (folder)}<code class="folder">{folder}</code>{/each}
      </span>
      <button class="primary-outline" onclick={() => pick(code)}>Change…</button>
    </div>
  {/if}
  <p class="muted">
    The folders that hold the source code, relative to <code>{status.root}</code>. cdec analyzes
    only these folders. It ignores tests, documentation and other files outside them.
  </p>
  {#if wholeProject}
    <p class="badge warn wrap">
      cdec now reads every folder of the project. Choose the folder that holds your code.
    </p>
  {/if}
  {#if moved && status.reference}
    <div class="wrap notice">
      <p>
        Class names come from the folders, so the reference can show every class as changed.
        Make the code of these folders the reference.
      </p>
      <button onclick={() => openWizard({ kind: "accept-code" })}>
        Accept the code as the reference…
      </button>
    </div>
  {/if}

  <details open={own.length > 0}>
    <summary>
      The folders of each step:
      {own.length === 0
        ? "every step reads the code folders"
        : `${own.map((r) => STEPS[r.step].label).join(", ")} ${own.length === 1 ? "reads" : "read"} other folders`}
    </summary>
    <p class="muted intro">
      Four steps read the code. Each one reads the code folders, unless you give it folders of its
      own. Do this only when one step must see less code or other code. For example, the check
      covers one service of a monorepo, and the diagrams show every service.
    </p>
    <table>
      <tbody>
        {#each steps as r (r.step)}
          <tr>
            <th scope="row">
              {STEPS[r.step].label}
              <span class="what">{STEPS[r.step].text}</span>
            </th>
            <td>
              {#each names(r.folders) as folder (folder)}<code class="step">{folder}</code>{/each}
              <span class="from">{r.own ? "its own folders" : "the code folders"}</span>
            </td>
            <td class="actions">
              <button
                aria-label="Give {STEPS[r.step].label} its own folders"
                onclick={() => pick(r)}>Change…</button
              >
              {#if r.own}
                <button
                  aria-label="Use the code folders for {STEPS[r.step].label}"
                  onclick={() => set(r.step, [])}>Reset</button
                >
              {/if}
            </td>
          </tr>
        {/each}
      </tbody>
    </table>
    <p class="muted intro">
      The app writes the <code>scopes:</code> setting of <code>rules.yaml</code>. Class names come
      from the folders, so a step with other folders can name the same class in another way.
    </p>
    {#if mismatch}
      <p class="badge warn wrap">
        Check and Snapshots read different folders. The class names can differ, so the check can
        report every class as changed.
      </p>
    {/if}
  </details>
</section>

{#if picking}
  {@const r = picking}
  <Modal
    open
    title={r.step === "source" ? "Folders with the code" : `Folders of the step ${STEPS[r.step].label}`}
    onclose={() => (picking = null)}
  >
    <div class="jy">
      {#if error}<p class="error" role="alert">{error}</p>{/if}
      <p class="muted">
        Package names start at each folder, so choose the folder that your imports start from.
      </p>
      <FolderList bind:folders={draft} root={status.root} />
    </div>
    {#snippet footer()}
      <div class="jy row">
        <button onclick={() => (picking = null)}>Cancel</button>
        <button
          class="primary"
          disabled={busy || draft.length === 0}
          onclick={() => set(r.step, draft)}>{busy ? "Saving…" : "Save the folders"}</button
        >
      </div>
    {/snippet}
  </Modal>
{/if}

<style>
  .current {
    justify-content: space-between;
    flex-wrap: nowrap;
    margin: 0.35rem 0;
  }
  .folder {
    font-size: 0.9rem;
    font-weight: 600;
    padding: 0.2rem 0.45rem;
    overflow-wrap: anywhere;
  }
  .step {
    display: inline-block;
    margin: 0 0.2rem 0.2rem 0;
  }
  .primary-outline {
    flex: none;
  }
  details {
    margin-top: 0.5rem;
  }
  summary {
    cursor: pointer;
    font-size: 0.85rem;
  }
  .intro {
    font-size: 0.8rem;
    margin: 0.4rem 0;
  }
  table {
    width: 100%;
    border-collapse: collapse;
  }
  th,
  td {
    padding: 0.35rem 0.4rem 0.35rem 0;
    border-top: 1px solid var(--border);
    vertical-align: top;
  }
  th {
    text-align: left;
    font-weight: 600;
    width: 60%;
  }
  .what {
    display: block;
    font-weight: 400;
    font-size: 0.75rem;
    color: var(--muted);
  }
  td {
    overflow-wrap: anywhere;
  }
  .from {
    display: block;
    font-size: 0.72rem;
    color: var(--muted);
  }
  .actions {
    text-align: right;
    white-space: nowrap;
  }
  .actions button {
    padding: 0.05rem 0.4rem;
    font-size: 0.75rem;
    margin-left: 0.2rem;
  }
  .wrap {
    display: block;
    white-space: normal;
    border-radius: 6px;
    padding: 0.3rem 0.5rem;
    margin-top: 0.4rem;
  }
  .notice {
    background: #fef3c7;
    color: #92400e;
    font-size: 0.82rem;
  }
</style>
