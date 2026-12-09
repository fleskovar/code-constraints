package orders

Receipt :: struct {
	total: f64,
}

make_receipt :: proc(total: f64) -> Receipt {
	return Receipt{total}
}

apply_discount :: proc(r: ^Receipt, pct: f64) {
	r.total = r.total * (1 - pct)
}
