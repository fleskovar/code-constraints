module Pricing
using CdecRules

@stateless mode="init" mutable struct Pricer
    rate::Float64
    history::Vector{Float64}
end

Pricer(rate) = Pricer(rate, Float64[])

price(p::Pricer, x) = x * p.rate

function retune(p::Pricer, r)
    p.rate = r
end

function remember(p::Pricer, x)
    push!(p.history, x)
end
end
