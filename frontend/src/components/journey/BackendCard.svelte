<script lang="ts">
  // The engine that parses and analyzes the code: `backend:` in rules.yaml,
  // the setting of `cdec set --backend`. The diagrams, the checks and the
  // locks of the app follow it, and so does `cdec` in a terminal.
  import { api, type Backend, type JourneyStatus, type ProjectInfo } from "../../lib/api";

  let {
    project,
    status,
    onchange,
  }: {
    project: ProjectInfo;
    status: JourneyStatus;
    onchange: (next: JourneyStatus) => void;
  } = $props();

  const LABELS: Record<Backend, { label: string; text: string }> = {
    python: { label: "Python", text: "The engines of the Python package." },
    odin: { label: "Odin", text: "The compiled port of the engines, shipped with the package." },
  };

  let error = $state("");
  let busy = $state(false);

  async function choose(backend: Backend) {
    if (backend === status.backend) return;
    error = "";
    busy = true;
    try {
      onchange(await api.setBackend(project.id, backend));
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<section class="card" id="backend-card">
  <h2>Analysis backend</h2>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  <div class="row choices" role="radiogroup" aria-label="Analysis backend">
    {#each ["python", "odin"] as const as b (b)}
      <label class:off={!status.backends.includes(b)}>
        <input
          type="radio"
          name="backend"
          checked={status.backend === b}
          disabled={busy || !status.backends.includes(b)}
          onchange={() => choose(b)}
        />
        <strong>{LABELS[b].label}</strong>
        <span class="muted">{LABELS[b].text}</span>
      </label>
    {/each}
  </div>
  <p class="muted">
    The engine that parses the code and runs the checks and the locks. The two give the same
    models and issues. The app writes the <code>backend:</code> setting of <code>rules.yaml</code>,
    so <code>cdec</code> in a terminal uses the same engine (<code>cdec set --backend</code>).
  </p>
  {#if !status.backends.includes("odin")}
    <p class="muted">The Odin binary is not available on this machine.</p>
  {/if}
  {#if status.backend_from_env}
    <p class="badge warn wrap">
      <code>CDEC_BACKEND</code> is set where the app runs, and it overrides this setting.
    </p>
  {/if}
  <p class="muted note">
    Python locks recorded with one backend report a digest change with the other
    (<code>py-ast/1</code> and <code>py-ts/1</code>). Record them again on the Rules page after a
    change of backend.
  </p>
</section>

<style>
  .choices {
    flex-direction: column;
    align-items: stretch;
    gap: 0.3rem;
    margin: 0.4rem 0;
  }
  label {
    display: flex;
    gap: 0.5rem;
    align-items: baseline;
    cursor: pointer;
  }
  label.off {
    opacity: 0.5;
    cursor: not-allowed;
  }
  .wrap {
    display: block;
    white-space: normal;
    border-radius: 6px;
    padding: 0.3rem 0.5rem;
  }
  .note {
    font-size: 0.78rem;
  }
</style>
