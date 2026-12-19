// The places of the frames of a sequence diagram (`alt`, `opt`, `loop`).

/** A frame covers the message rows `startRow` to `endRow`, both included. */
export interface FrameRows {
  startRow: number;
  endRow: number;
}

export interface FrameBox {
  top: number;
  bottom: number;
  /** How many frames hold this one. */
  depth: number;
}

export interface SequenceLayout {
  /** The middle of each message row: the place of its arrow. */
  rowMiddles: number[];
  height: number;
  boxes: FrameBox[];
}

/**
 * The rows and the frames, from 0 down. Each frame gets a line for its title
 * above its first row, so the title never covers a message or the title of a
 * frame that starts on the same row.
 *
 * The parser lists an inner frame before the frame that holds it: of two frames
 * with the same rows, the later one is the outer one.
 */
export function layoutFrames(
  given: readonly FrameRows[],
  rowCount: number,
  rowHeight: number,
  titleHeight: number,
  endGap: number,
): SequenceLayout {
  // A removed frame of a comparison has the rows of the old diagram.
  const row = (r: number) => Math.min(r, rowCount - 1);
  const frames = given.map((f) => ({ startRow: row(f.startRow), endRow: row(f.endRow) }));
  const holds = (outer: number, inner: number): boolean => {
    const [o, i] = [frames[outer], frames[inner]];
    if (outer === inner || o.startRow > i.startRow || o.endRow < i.endRow) return false;
    return o.startRow < i.startRow || o.endRow > i.endRow || outer > inner;
  };
  const count = (test: (j: number) => boolean) => frames.filter((_, j) => test(j)).length;

  const rowTops: number[] = [];
  let y = 0;
  for (let r = 0; r < rowCount; r++) {
    y += titleHeight * count((j) => frames[j].startRow === r);
    rowTops.push(y);
    y += rowHeight;
    y += endGap * count((j) => frames[j].endRow === r);
  }
  return {
    rowMiddles: rowTops.map((top) => top + rowHeight / 2),
    height: y,
    boxes: frames.map((f, i) => ({
      top:
        rowTops[f.startRow] -
        titleHeight * (1 + count((j) => holds(i, j) && frames[j].startRow === f.startRow)),
      bottom:
        rowTops[f.endRow] +
        rowHeight +
        endGap * count((j) => holds(i, j) && frames[j].endRow === f.endRow),
      depth: count((j) => holds(j, i)),
    })),
  };
}
