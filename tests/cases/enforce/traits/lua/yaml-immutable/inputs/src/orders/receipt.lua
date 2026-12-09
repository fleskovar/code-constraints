local Receipt = {}
Receipt.__index = Receipt

function Receipt.new(total)
  local self = setmetatable({}, Receipt)
  self.total = total
  return self
end

function Receipt:apply_discount(pct)
  self.total = self.total * (1 - pct)
end

return Receipt
