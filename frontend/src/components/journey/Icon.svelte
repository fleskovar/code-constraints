<script lang="ts" module>
  // Line icons, drawn on a 24 by 24 grid. The app ships no icon font.
  const PATHS = {
    folder: "M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z",
    shield: "M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6z",
    flag: "M5 21V4m0 1h12l-2 4 2 4H5",
    bookmark: "M6 3h12v18l-6-4-6 4z",
    gate: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM8 12l3 3 5-6",
    bell: "M6 16v-5a6 6 0 1 1 12 0v5l2 2H4zM10 20a2 2 0 0 0 4 0",
    code: "M8 7l-5 5 5 5M16 7l5 5-5 5",
    proposal:
      "M9 18h6M10 21h4M12 3a6 6 0 0 0-4 10.5c.8.8 1 1.5 1 2.5h6c0-1 .2-1.7 1-2.5A6 6 0 0 0 12 3z",
    clock: "M12 3a9 9 0 1 0 0 18 9 9 0 0 0 0-18zM12 7v5l3 2",
    file: "M6 3h8l4 4v14H6zM14 3v4h4",
    eye: "M2 12s4-7 10-7 10 7 10 7-4 7-10 7-10-7-10-7zM12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6z",
    check: "M5 12l5 5 9-10",
    camera: "M4 8h3l2-3h6l2 3h3v11H4zM12 10a3.5 3.5 0 1 0 0 7 3.5 3.5 0 0 0 0-7z",
    pencil: "M4 20h4L19 9l-4-4L4 16zM14 6l4 4",
    trash: "M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13",
    gear: "M12 9a3 3 0 1 0 0 6 3 3 0 0 0 0-6zM12 2v3M12 19v3M4.9 4.9l2.1 2.1M17 17l2.1 2.1M2 12h3M19 12h3M4.9 19.1L7 17M17 7l2.1-2.1",
    refresh: "M20 11a8 8 0 0 0-14-5L3 9M3 4v5h5M4 13a8 8 0 0 0 14 5l3-3M21 20v-5h-5",
    book: "M4 5a2 2 0 0 1 2-2h13v16H6a2 2 0 0 0-2 2zM4 19V5M8 7h7",
    boxes: "M3 4h7v6H3zM14 14h7v6h-7zM6.5 10v7H14",
    package: "M12 3l8 4v10l-8 4-8-4V7zM4 7l8 4 8-4M12 11v10",
    sequence: "M6 3v18M18 3v18M6 8h11M14 5l3 3-3 3M18 16H7M10 13l-3 3 3 3",
    spine: "M12 3v18M12 6h6M12 11H6M12 16h7",
    components: "M8 5h12v5H8zM8 14h12v5H8zM4 6h4M4 9h4M4 15h4M4 18h4",
    building: "M5 21V4h9v17M14 9h5v12M3 21h18M8 8h3M8 12h3M8 16h3",
    activity: "M12 3v4M12 7l5 4-5 4-5-4zM12 15v6",
    more: "M5 12h.01M12 12h.01M19 12h.01",
    compare: "M8 4v16M4 8l4-4 4 4M16 20V4M12 16l4 4 4-4",
    lock: "M6 11h12v10H6zM8 11V7a4 4 0 0 1 8 0v4",
  };
  export type IconName = keyof typeof PATHS;
</script>

<script lang="ts">
  let { name, size = 16 }: { name: IconName; size?: number } = $props();
</script>

<svg
  width={size}
  height={size}
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="2"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
>
  <path d={PATHS[name]} />
</svg>
