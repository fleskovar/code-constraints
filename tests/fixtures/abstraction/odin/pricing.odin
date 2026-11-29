package pricing

// The cases of the abstraction engine: a guard, a side effect, two constants.

Order :: struct {
	prices:  []f64,
	audited: bool,
}

total_price :: proc(items: []f64, rate: f64) -> f64 {
	total := 0.0
	for price in items {
		total += price * rate
	}
	return total * 100 / 100
}

checked_total_price :: proc(items: []f64, rate: f64) -> f64 {
	if len(items) == 0 {
		return 0
	}
	total := 0.0
	for price in items {
		total += price * rate
	}
	return total * 100 / 100
}

order_total :: proc(order: ^Order) -> f64 {
	sum := 0.0
	for price in order.prices {
		if price > 0 {
			sum += price * 2
		}
	}
	return sum
}

audited_order_total :: proc(order: ^Order) -> f64 {
	sum := 0.0
	for price in order.prices {
		if price > 0 {
			sum += price * 2
		}
	}
	order.audited = true
	return sum
}

count_active :: proc(states: []string) -> int {
	count := 0
	for state in states {
		if state == "active" {
			count += 1
		}
	}
	return count
}

count_paid :: proc(states: []string) -> int {
	count := 0
	for state in states {
		if state == "paid" {
			count += 1
		}
	}
	return count
}
