package billing

Repo :: struct {
	hits: int,
}

//@cdec stateless(mode = "init", deep = true)
Invoicer :: struct {
	rate: f64,
	name: string,
	repo: ^Repo,
}
