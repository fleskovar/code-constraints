# The cases of the abstraction engine: a guard, a side effect, two constants.
module Pricing

mutable struct Order
    prices::Vector{Float64}
    audited::Bool
end

function total_price(items::Vector{Float64}, rate::Float64)::Float64
    total = 0.0
    for price in items
        total += price * rate
    end
    round(total * 100) / 100
end

function checked_total_price(items::Vector{Float64}, rate::Float64)::Float64
    if isempty(items)
        return 0.0
    end
    total = 0.0
    for price in items
        total += price * rate
    end
    round(total * 100) / 100
end

function order_total(order::Order)::Float64
    sum = 0.0
    for price in order.prices
        if price > 0
            sum += price * 2
        end
    end
    return sum
end

function audited_order_total(order::Order)::Float64
    sum = 0.0
    for price in order.prices
        if price > 0
            sum += price * 2
        end
    end
    order.audited = true
    return sum
end

function count_active(states::Vector{String})::Int
    count = 0
    for state in states
        if state == "active"
            count += 1
        end
    end
    return count
end

function count_paid(states::Vector{String})::Int
    count = 0
    for state in states
        if state == "paid"
            count += 1
        end
    end
    return count
end

end
