import { Pool } from "pg";
import { EventBus } from "../infra/bus";
import { InsufficientFunds } from "./errors";

// Spec 11.2: a lost update behind an await.
export class WalletService {
  constructor(private readonly db: Pool, private readonly bus: EventBus) {}

  async debit(walletId: string, amount: number): Promise<void> {
    const { rows } = await this.db.query("SELECT balance FROM wallets WHERE id = $1", [walletId]);
    const balance = Number(rows[0].balance);
    if (balance < amount) throw new InsufficientFunds(walletId);
    await this.db.query("UPDATE wallets SET balance = $1 WHERE id = $2", [balance - amount, walletId]);
    void this.bus.publish({ type: "WalletDebited", walletId, amount });
  }
}

// The fix: one atomic statement that also writes the event to an outbox.
export class WalletServiceFixed {
  constructor(private readonly db: Pool) {}

  async debit(walletId: string, amount: number): Promise<void> {
    const result = await this.db.query(
      `WITH debited AS (
         UPDATE wallets SET balance = balance - $1 WHERE id = $2 AND balance >= $1 RETURNING id
       )
       INSERT INTO outbox (type, wallet_id) SELECT 'WalletDebited', id FROM debited`,
      [amount, walletId],
    );
    if (result.rowCount === 0) throw new InsufficientFunds(walletId);
  }
}
