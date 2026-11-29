-- The cases of the abstraction engine: a guard, a side effect, two constants.
local M = {}

function M.total_price(items, rate)
  local total = 0
  for _, price in ipairs(items) do
    total = total + price * rate
  end
  return math.floor(total * 100) / 100
end

function M.checked_total_price(items, rate)
  if #items == 0 then
    return 0
  end
  local total = 0
  for _, price in ipairs(items) do
    total = total + price * rate
  end
  return math.floor(total * 100) / 100
end

function M.order_total(order)
  local sum = 0
  for _, line in ipairs(order.lines) do
    if line.quantity > 0 then
      sum = sum + line.price * line.quantity
    end
  end
  return sum
end

function M.audited_order_total(order)
  local sum = 0
  for _, line in ipairs(order.lines) do
    if line.quantity > 0 then
      sum = sum + line.price * line.quantity
    end
  end
  order.audited = true
  return sum
end

function M.active_names(rows)
  local out = {}
  for _, row in ipairs(rows) do
    if row.status == "active" then
      out[#out + 1] = row.name
    end
  end
  return out
end

function M.paid_names(rows)
  local out = {}
  for _, row in ipairs(rows) do
    if row.state == "paid" then
      out[#out + 1] = row.name
    end
  end
  return out
end

return M
