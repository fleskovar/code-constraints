using CdecRules

@immutable mutable struct Order
    total::Int
end

function change(o::Order, total::Int)
    o.total = total
end

@locked function label(o::Order)
    return "order"
end
