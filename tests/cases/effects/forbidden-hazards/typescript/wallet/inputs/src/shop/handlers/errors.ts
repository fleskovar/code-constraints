export class InsufficientFunds extends Error {
  constructor(readonly walletId: string) {
    super(`wallet ${walletId} has insufficient funds`);
  }
}
