<script lang="ts">
  // The Stop hook of the coding agent: Claude Code runs `cdec check` before
  // it ends a turn, and continues the work while the check fails. The hook is
  // in `.claude/settings.local.json` (`agent_hook.py`). A page that has the
  // Timeline info passes `hook`; another page leaves it null and the switch
  // reads it.
  import { api, type ProjectInfo, type TimelineInfo } from "../../lib/api";

  let {
    project,
    hook = $bindable(null),
    file = ".claude/settings.local.json",
    configured = true,
    onChange,
  }: {
    project: ProjectInfo;
    hook?: boolean | null;
    file?: string;
    configured?: boolean;
    onChange?: (info: TimelineInfo) => void;
  } = $props();

  let busy = $state(false);
  let error = $state("");

  $effect(() => {
    if (hook !== null) return;
    api
      .timeline(project.id)
      .then((t) => ((hook = t.hook), (file = t.hook_file), (configured = t.configured)))
      .catch((e: Error) => (error = e.message));
  });

  async function toggle() {
    busy = true;
    error = "";
    try {
      const info = await api.setAgentHook(project.id, !hook);
      hook = info.hook;
      onChange?.(info);
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="hook row">
  <label class="row" title="Claude Code runs cdec check before it ends a turn. While the check fails, the agent continues. The hook is in {file}, a local file: do not commit it.">
    <input type="checkbox" role="switch" checked={hook === true} disabled={busy || hook === null || !configured} onchange={toggle} />
    <span>Agent hook: <strong>{hook ? "on" : "off"}</strong></span>
  </label>
  <span class="muted">
    {#if !configured}
      The hook needs a <code>.cdec/rules.yaml</code>.
    {:else if hook}
      The coding agent cannot end a turn while <code>cdec check</code> fails.
    {:else}
      Turn it on, and the coding agent runs <code>cdec check</code> before it ends a turn.
    {/if}
  </span>
  {#if error}<span class="error" role="alert">{error}</span>{/if}
</div>

<style>
  .hook {
    gap: 0.5rem;
  }
  .hook label {
    gap: 0.35rem;
    cursor: pointer;
  }
</style>
