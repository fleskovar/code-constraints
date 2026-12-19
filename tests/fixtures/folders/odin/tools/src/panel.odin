package panels

Panel :: struct {
	using order: Order,
	cash: Cash,
}

open :: proc() -> bool {
	return true
}
