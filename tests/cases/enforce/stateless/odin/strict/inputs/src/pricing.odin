package pricing

//@cdec stateless
Pricer :: struct {
	rate: f64,
}

//@cdec stateless
Formatter :: struct {}

render :: proc(f: ^Formatter, n: int) -> int {
	return n
}
