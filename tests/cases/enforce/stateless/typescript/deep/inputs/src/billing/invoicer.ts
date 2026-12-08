import { stateless } from "../cdec-rules";

export class Repo {
  cache = new Map<string, number>();
}

@stateless({ mode: "init", deep: true })
export class Invoicer {
  readonly rate: number;
  readonly codes: ReadonlyArray<string>;
  readonly repo: Repo;

  constructor(rate: number, codes: ReadonlyArray<string>, repo: Repo) {
    this.rate = rate;
    this.codes = codes;
    this.repo = repo;
  }
}
