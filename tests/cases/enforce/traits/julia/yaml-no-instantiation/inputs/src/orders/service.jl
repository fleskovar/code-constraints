module Orders

using CdecRules

struct Receipt
    total::Float64
end

struct CheckoutService
    seq::Int
end

function quick_receipt(c::CheckoutService, total::Float64)::Receipt
    return Receipt(total)
end

end
