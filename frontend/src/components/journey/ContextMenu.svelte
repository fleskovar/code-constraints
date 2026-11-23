<script lang="ts" module>
  export interface MenuItem {
    label: string;
    action: () => void;
    disabled?: boolean;
    /** The tooltip. Give the reason when the item is disabled. */
    hint?: string;
  }
  /** `null` is a separator line. */
  export type MenuEntry = MenuItem | null;
</script>

<script lang="ts">
  // A right-click menu for the elements of a page (not of a canvas: the canvas
  // has NodeContextMenu). The page calls `open(event, title, entries)` from
  // `oncontextmenu`. The context-menu key of the keyboard also sends that
  // event, to the focused element, so the menu opens next to it.
  import { tick } from "svelte";

  let menu = $state<{ x: number; y: number; title: string; entries: MenuEntry[] } | null>(null);
  let el: HTMLElement | undefined = $state();
  let opener: HTMLElement | null = null;

  export async function open(event: MouseEvent, title: string, entries: MenuEntry[]) {
    event.preventDefault();
    opener = event.currentTarget instanceof HTMLElement ? event.currentTarget : null;
    let { clientX: x, clientY: y } = event;
    if (x === 0 && y === 0 && opener) {
      const r = opener.getBoundingClientRect();
      x = r.left + 8;
      y = r.bottom;
    }
    menu = { x, y, title, entries };
    await tick();
    if (!menu || !el) return;
    const r = el.getBoundingClientRect();
    menu.x = Math.max(4, Math.min(menu.x, window.innerWidth - r.width - 4));
    menu.y = Math.max(4, Math.min(menu.y, window.innerHeight - r.height - 4));
    buttons()[0]?.focus();
  }

  function close(refocus = false) {
    menu = null;
    if (refocus) opener?.focus();
  }

  const buttons = () => [...(el?.querySelectorAll<HTMLButtonElement>("button:not(:disabled)") ?? [])];

  function run(item: MenuItem) {
    close(true);
    item.action();
  }

  function onKey(e: KeyboardEvent) {
    e.stopPropagation();
    if (e.key === "Escape" || e.key === "Tab") {
      e.preventDefault();
      close(true);
      return;
    }
    const list = buttons();
    const i = list.indexOf(document.activeElement as HTMLButtonElement);
    const next = { ArrowDown: (i + 1) % list.length, ArrowUp: (i - 1 + list.length) % list.length, Home: 0, End: list.length - 1 }[
      e.key
    ];
    if (next === undefined) return;
    e.preventDefault();
    list[next]?.focus();
  }

  function onOutside(e: Event) {
    if (menu && !(e.target instanceof Element && el?.contains(e.target))) close();
  }
</script>

<svelte:window onpointerdown={onOutside} onblur={() => close()} onresize={() => close()} />

{#if menu}
  <!-- svelte-ignore a11y_no_static_element_interactions -->
  <div
    class="context-menu"
    role="menu"
    aria-label="Actions for {menu.title}"
    tabindex="-1"
    bind:this={el}
    style="left:{menu.x}px;top:{menu.y}px"
    onkeydown={onKey}
    oncontextmenu={(e) => e.preventDefault()}
  >
    <div class="title" title={menu.title}>{menu.title}</div>
    {#each menu.entries as entry, i (i)}
      {#if entry === null}
        <hr />
      {:else}
        <button role="menuitem" disabled={entry.disabled} title={entry.hint} onclick={() => run(entry)}>
          {entry.label}
        </button>
      {/if}
    {/each}
  </div>
{/if}

<style>
  .context-menu {
    position: fixed;
    z-index: 50;
    min-width: 14rem;
    padding: 0.25rem;
    background: var(--surface, #fff);
    border: 1px solid var(--border, #e5e7eb);
    border-radius: 6px;
    box-shadow: 0 6px 20px rgba(0, 0, 0, 0.18);
    font-size: 0.82rem;
  }
  .context-menu:focus {
    outline: none;
  }
  .title {
    padding: 0.2rem 0.5rem 0.3rem;
    max-width: 20rem;
    font-weight: 600;
    color: var(--muted, #6b7280);
    font-size: 0.72rem;
    overflow: hidden;
    text-overflow: ellipsis;
    white-space: nowrap;
  }
  button {
    display: block;
    width: 100%;
    padding: 0.3rem 0.5rem;
    border: none;
    border-radius: 4px;
    background: transparent;
    font: inherit;
    color: var(--fg, #1a1a1a);
    text-align: left;
    cursor: pointer;
    white-space: nowrap;
  }
  button:hover:not(:disabled),
  button:focus-visible {
    background: var(--hover, #f1f5f9);
    outline: none;
  }
  button:disabled {
    opacity: 0.45;
    cursor: not-allowed;
  }
  hr {
    border: none;
    border-top: 1px solid var(--border, #e5e7eb);
    margin: 0.25rem 0;
  }
</style>
