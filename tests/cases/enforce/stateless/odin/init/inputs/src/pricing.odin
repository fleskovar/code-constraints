package pricing

//@cdec stateless(mode = "init")
Pricer :: struct {
	rate:    f64,
	history: [dynamic]f64,
}

init_pricer :: proc(p: ^Pricer, rate: f64) {
	p.rate = rate
}

price :: proc(p: ^Pricer, x: f64) -> f64 {
	return x * p.rate
}

retune :: proc(p: ^Pricer, rate: f64) {
	p.rate = rate
}

remember :: proc(p: ^Pricer, x: f64) {
	append(&p.history, x)
}
