package orders

Receipt :: struct {
	total: f64,
}

CheckoutService :: struct {
	seq: int,
}

quick_receipt :: proc(c: ^CheckoutService, total: f64) -> Receipt {
	return Receipt{total}
}
