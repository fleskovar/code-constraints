// The paths of the folders of a codebase, as rules.yaml writes them.

const slashes = (path: string) => path.replaceAll("\\", "/").replace(/(?<!^|:)\/+$/, "");

/** `path` relative to `root` when it is in it. Any other path stays absolute:
 *  the server writes it. Windows paths compare with no regard to case. */
export function relativeTo(path: string, root: string): string {
  const [p, r] = [slashes(path), slashes(root)];
  const fold = (s: string) => (/^[a-z]:/i.test(s) ? s.toLowerCase() : s);
  if (fold(p) === fold(r)) return ".";
  const inside = r.endsWith("/") ? r : `${r}/`;
  return fold(p).startsWith(fold(inside)) ? p.slice(inside.length) : p;
}

/** A name for the codebase of some folders: the last folder name that says
 *  more than `src`. Empty when there is none. */
export function suggestName(folders: string[], taken: string[]): string {
  const generic = new Set(["src", "source", "code", "lib", "app", ".", ".."]);
  const parts = slashes(folders[0] ?? "").split("/").filter(Boolean).reverse();
  const name = (parts.find((p) => !generic.has(p.toLowerCase()) && !/^[a-z]:$/i.test(p)) ?? "")
    .replace(/[^A-Za-z0-9_-]+/g, "-")
    .replace(/^[-_]+|-+$/g, "");
  return taken.some((t) => t.toLowerCase() === name.toLowerCase()) ? "" : name;
}
