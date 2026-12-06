export interface DomainEvent {
  type: string;
  walletId: string;
  amount: number;
}

export interface EventBus {
  publish(event: DomainEvent): Promise<void>;
}
