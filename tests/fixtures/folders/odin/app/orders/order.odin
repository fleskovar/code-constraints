package orders

//@cdec immutable
Order :: struct {
	total: int,
}

change :: proc(o: ^Order, total: int) {
	o.total = total
}

//@cdec locked
label :: proc(o: ^Order) -> string {
	return "order"
}
