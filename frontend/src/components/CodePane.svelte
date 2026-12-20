<script lang="ts">
  // Some extracts of the source code between the texts of a step. A mark has the
  // colour of the name in the text that it belongs to. A mark that points to another
  // extract has a number, and that extract has the same number. The server found
  // and cut the text (web/extracts.py), so this component only draws it.
  import { api, type ReviewExtract } from "../lib/api";
  import { review } from "../lib/state/review.svelte";
  import { foldRows, tintOf } from "../lib/walkthrough";

  let {
    projectId,
    extracts,
    show,
    saved = false,
  }: {
    projectId: string;
    /** All the extracts of the step: a number can point to one in another block. */
    extracts: ReviewExtract[];
    /** The ones of this block. */
    show: number[];
    /** The code of a saved walkthrough: the file of today can be different. */
    saved?: boolean;
  } = $props();

  let error = $state("");
  // The folds that the reader opened: the key of the extract and the first line.
  let opened = $state<Record<string, boolean>>({});

  // The number of each extract that a mark points to, in the order of the marks.
  const numbers = $derived([...new Set(extracts.flatMap((e) => e.links.map(([, to]) => to)))]);
  const numberOf = (i: number | undefined) => (i === undefined ? 0 : numbers.indexOf(i) + 1);
  // `pkg.sub.Cart.total` is `Cart.total`. The tooltip has the full name.
  const nameOf = (e: ReviewExtract) => e.symbol.split(".").slice(-2).join(".") || e.file.split("/").at(-1);
  const keyOf = (e: ReviewExtract) => `${e.at}|${e.file}|${e.symbol}|${e.start}`;
  const blocksOf = (e: ReviewExtract) => foldRows(e.rows.map((row) => row.some(([, , mark]) => mark >= 0)));
  const linkOf = (e: ReviewExtract, mark: number) => e.links.find(([m]) => m === mark)?.[1];

  const tint = (e: ReviewExtract, mark: number) => tintOf(e.tints[mark] ?? 0);
  // A number has the colour of the mark that points to the extract.
  const tintOfNumber = (i: number) => {
    const from = extracts.find((e) => e.links.some(([, to]) => to === i));
    return from && tint(from, from.links.find(([, to]) => to === i)![0]);
  };
  const tintOfRow = (e: ReviewExtract, row: ReviewExtract["rows"][number]) => {
    const mark = row.find(([, , m]) => m >= 0)?.[2];
    return mark === undefined ? undefined : tint(e, mark);
  };

  // A click on a line number selects the line for the comment, Shift adds a range.
  function select(e: ReviewExtract, line: number, range: boolean) {
    const now = review.lines;
    const same = now?.file === e.file && now.at === e.at;
    if (range && same) review.lines = { ...now, from: Math.min(now.from, line), to: Math.max(now.to, line) };
    else if (same && now.from === line && now.to === line) review.lines = null;
    else review.lines = { file: e.file, at: e.at, from: line, to: line };
  }
  const selected = (e: ReviewExtract, line: number) =>
    review.lines?.file === e.file && review.lines.at === e.at && line >= review.lines.from && line <= review.lines.to;

  async function open(i: number) {
    const e = extracts[i];
    const first = e.rows.findIndex((row) => row.some(([, , mark]) => mark >= 0));
    error = "";
    try {
      await api.openExtract(projectId, review.step, i, e.start + Math.max(0, first));
    } catch (x) {
      error = (x as Error).message;
    }
  }
</script>

<section aria-label="Code">
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  <div class="grid">
    {#each show as i (keyOf(extracts[i]) + "|" + i)}
      {@const e = extracts[i]}
      <article>
        <header>
          {#if numberOf(i)}<span class="number" style:--tint={tintOfNumber(i)}>{numberOf(i)}</span>{/if}
          <strong title={e.symbol} class:tinted={e.tint >= 0} style:--tint={e.tint >= 0 ? tintOf(e.tint) : undefined}>{nameOf(e)}</strong>
          {#if e.at === "plan"}<span class="old" title="This code does not exist yet">planned</span>{:else if e.at !== "code"}<span class="old" title="The text at the commit {e.at.slice(4)}">{e.at.slice(4, 11)}</span>{/if}
          {#if e.at === "code" && !saved}
            <button class="file" onclick={() => open(i)} title="Open the file in the editor">{e.file}:{e.start}</button>
          {:else}
            <span class="file">{e.file}{e.at === "plan" ? "" : `:${e.start}`}</span>
          {/if}
        </header>
        <div class="code">
          {#each blocksOf(e) as block (block.from)}
            {@const fold = `${keyOf(e)}|${block.from}`}
            {#if block.hidden && !opened[fold]}
              <button class="fold" onclick={() => (opened[fold] = true)}>Show {block.to - block.from} more lines</button>
            {:else}
              {#each e.rows.slice(block.from, block.to) as row, r (r)}
                {@const line = e.start + block.from + r}
                <div class="row" class:selected={selected(e, line)} class:marked={tintOfRow(e, row)} style:--tint={tintOfRow(e, row)}>
                  {#if saved}<span class="no">{line}</span>{:else}<button
                      class="no"
                      tabindex="-1"
                      title="Comment on this line. Shift + click selects more lines."
                      onclick={(ev) => select(e, line, ev.shiftKey)}>{line}</button
                    >{/if}<code
                    >{#each row as [kind, part, mark], p (p)}{@const to = numberOf(linkOf(e, mark))}{#if mark < 0}<span
                          class={kind}>{part}</span
                        >{:else}<mark class={kind} data-mark={mark} style:--tint={tint(e, mark)}>{part}</mark>{#if to && row[p + 1]?.[2] !== mark}<span
                            class="number"
                            style:--tint={tint(e, mark)}
                            title="Goes to {nameOf(extracts[numbers[to - 1]])}">{to}</span
                          >{/if}{/if}{/each}</code
                  >
                </div>
              {/each}
            {/if}
          {/each}
        </div>
      </article>
    {/each}
  </div>
</section>

<style>
  /* Two extracts are side by side while each one has room for a line of code. */
  .grid {
    display: grid;
    grid-template-columns: repeat(auto-fit, minmax(min(100%, 36rem), 1fr));
    align-items: start;
    gap: 0.9rem;
  }
  article {
    min-width: 0;
    max-width: 62rem;
    border: 1px solid var(--border);
    border-radius: 8px;
    background: var(--surface);
  }
  header {
    display: flex;
    align-items: baseline;
    flex-wrap: wrap;
    gap: 0.2rem 0.6rem;
    padding: 0.4rem 0.75rem;
    border-bottom: 1px solid var(--border);
    font-size: 0.9rem;
  }
  header strong {
    overflow-wrap: anywhere;
  }
  .tinted {
    color: var(--tint);
  }
  .file {
    margin-left: auto;
    padding: 0;
    border: 0;
    background: none;
    color: var(--muted);
    font: inherit;
    font-size: 0.8rem;
    overflow-wrap: anywhere;
  }
  button.file {
    cursor: pointer;
  }
  button.file:hover {
    color: var(--accent);
    text-decoration: underline;
  }
  .old {
    padding: 0 0.4rem;
    border-radius: 999px;
    background: #fef3c7;
    color: #92400e;
    font-size: 0.75rem;
  }
  .number {
    display: inline-block;
    min-width: 1.25rem;
    border-radius: 999px;
    background: var(--tint, #4b5563);
    color: white;
    font: 600 0.75rem/1.25rem system-ui, sans-serif;
    text-align: center;
  }
  code .number {
    margin-left: 0.3rem;
  }
  .code {
    padding: 0.4rem 0;
    font-family: ui-monospace, "Cascadia Code", Consolas, monospace;
    font-size: 0.84rem;
    line-height: 1.6;
  }
  .row {
    display: flex;
    border-left: 3px solid transparent;
  }
  .row.marked {
    border-left-color: var(--tint);
    background: color-mix(in srgb, var(--tint) 5%, transparent);
  }
  .row.selected {
    background: #dbeafe;
  }
  .row button,
  .fold {
    font: inherit;
    border: 0;
    background: none;
    cursor: pointer;
  }
  .row .no {
    flex: 0 0 3rem;
    box-sizing: border-box;
    align-self: flex-start;
    padding: 0 0.7rem 0 0;
    text-align: right;
    color: #9ca3af;
    user-select: none;
  }
  button.no:hover {
    color: var(--accent);
    text-decoration: underline;
  }
  code {
    flex: 1;
    min-width: 0;
    padding-right: 0.6rem;
    font: inherit;
    white-space: pre-wrap;
    overflow-wrap: anywhere;
    tab-size: 4;
  }
  .fold {
    display: block;
    width: 100%;
    padding: 0.1rem 0 0.1rem 3.2rem;
    text-align: left;
    background: var(--hover);
    color: var(--muted);
  }
  mark {
    background: color-mix(in srgb, var(--tint) 20%, transparent);
    border-radius: 3px;
    color: inherit;
    font-weight: 600;
  }
  .k {
    color: #7c2d92;
  }
  .s {
    color: #15703a;
  }
  .c {
    color: #6b7280;
    font-style: italic;
  }
  .n {
    color: #b45309;
  }
  .f {
    color: #1d4ed8;
  }
  .d {
    color: #92400e;
  }
  .error {
    margin: 0 0 0.5rem;
    color: #c63a3a;
  }
</style>
