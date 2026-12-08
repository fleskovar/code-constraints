module Pricing
using CdecRules

@stateless struct Pricer
    rate::Float64
end

@stateless struct Formatter
end

render(f::Formatter, n) = string("#", n)
end
