// The cases of the abstraction engine: a guard, a side effect, two constants.

export function totalPrice(items: number[], rate: number): number {
  let total = 0;
  for (const price of items) {
    total += price * rate;
  }
  return Math.round(total * 100) / 100;
}

export function checkedTotalPrice(items: number[], rate: number): number {
  if (items.length === 0) {
    return 0;
  }
  let total = 0;
  for (const price of items) {
    total += price * rate;
  }
  return Math.round(total * 100) / 100;
}

export function orderTotal(order: Order): number {
  let sum = 0;
  for (const line of order.lines) {
    if (line.quantity > 0) {
      sum += line.price * line.quantity;
    }
  }
  return sum;
}

export function auditedOrderTotal(order: Order): number {
  let sum = 0;
  for (const line of order.lines) {
    if (line.quantity > 0) {
      sum += line.price * line.quantity;
    }
  }
  order.audited = true;
  return sum;
}

export const activeUsers = (rows: Row[]): string[] => {
  const out: string[] = [];
  for (const row of rows) {
    if (row.status === "active") {
      out.push(row.name.trim());
    }
  }
  return out;
};

export const paidOrders = (rows: Row[]): string[] => {
  const out: string[] = [];
  for (const row of rows) {
    if (row.state === "paid") {
      out.push(row.name.trim());
    }
  }
  return out;
};
