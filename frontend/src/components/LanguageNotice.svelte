<script lang="ts">
  // The code has no class: most of the time the language or the folder is wrong. This
  // says what cdec read, what the files look like, and fixes the language in one click.
  import "./journey/journey.css";
  import { api, LANG_LABELS, type Lang, type ProjectInfo } from "../lib/api";
  import Icon from "./journey/Icon.svelte";

  let {
    project,
    folders,
    onlanguage,
    onoptions,
  }: {
    project: ProjectInfo;
    folders: string[];
    /** The language changed: open this project in place of the old one. */
    onlanguage: (next: ProjectInfo) => void;
    onoptions: () => void;
  } = $props();

  let detected = $state<Lang | null>(null);
  let error = $state("");
  let busy = $state(false);
  $effect(() => {
    const id = project.id;
    api.language(id).then((l) => project.id === id && (detected = l.detected)).catch(() => {});
  });
  const other = $derived(detected && detected !== project.lang ? detected : null);

  async function change(lang: Lang) {
    busy = true;
    error = "";
    try {
      onlanguage(await api.setLanguage(project.id, lang));
    } catch (e) {
      error = (e as Error).message;
    } finally {
      busy = false;
    }
  }
</script>

<div class="jy notice" role="status">
  <Icon name="bell" />
  <span class="grow">
    <strong>cdec found no class in the code.</strong>
    It read {#each folders as f, i (f)}{i ? ", " : ""}<code>{f}</code>{/each} as {LANG_LABELS[project.lang]}.
    {#if other}The files there look like <strong>{LANG_LABELS[other]}</strong>.{:else}Check the language and the code folders.{/if}
    {#if error}<span class="error">{error}</span>{/if}
  </span>
  {#if other}<button class="primary" disabled={busy} onclick={() => change(other)}>Change to {LANG_LABELS[other]}</button>{/if}
  <button onclick={onoptions}>Language and folders…</button>
</div>
