import { stateless } from "../cdec-rules";

@stateless
export class Counter {
  static readonly MAX = 10;
  count = 0;

  peek(): number {
    return this.count + 1;
  }
}

@stateless
export class Formatter {
  get prefix(): string {
    return "#";
  }

  render(n: number): string {
    return this.prefix + n;
  }
}
