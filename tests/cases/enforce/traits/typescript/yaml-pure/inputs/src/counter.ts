export class Counter {
  private n = 0;
  bump(): number { this.n++; return this.n; }
}
