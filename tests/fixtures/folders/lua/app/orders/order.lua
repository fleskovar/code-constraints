---@cdec immutable
local Order = {}
Order.__index = Order

function Order.new(total)
  local self = setmetatable({}, Order)
  self.total = total
  return self
end

function Order:change(total)
  self.total = total
end

---@cdec locked
function Order:label()
  return "order"
end

return Order
