module Orders

using CdecRules

mutable struct Receipt
    total::Float64
end

function Receipt(total::Float64, scale::Float64)
    return Receipt(total * scale)
end

function apply_discount(r::Receipt, pct::Float64)
    r.total = r.total * (1 - pct)
end

end
