import { stateless } from "../cdec-rules";

@stateless({ mode: "constants" })
export class Counter {
  static readonly MAX = 10;
  static hits = 0;
  count = 0;

  peek(): number {
    return this.count + Counter.MAX;
  }
}
