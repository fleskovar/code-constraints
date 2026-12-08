import { stateless } from "../cdec-rules";

@stateless({ mode: "init" })
export class Pricer {
  readonly rate: number;
  readonly history: number[];

  constructor(rate: number) {
    this.rate = rate;
    this.history = [];
  }

  remember(x: number): void {
    this.history.push(x);
  }
}

export class Auditor {
  wipe(p: Pricer): void {
    p.history.length = 0;
  }
}
