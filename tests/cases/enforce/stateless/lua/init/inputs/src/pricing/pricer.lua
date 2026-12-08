---@cdec stateless(mode = "init")
local Pricer = {}
Pricer.__index = Pricer

function Pricer.new(rate)
  local self = setmetatable({}, Pricer)
  self.rate = rate
  self.history = {}
  return self
end

function Pricer:price(x)
  return x * self.rate
end

function Pricer:retune(rate)
  self.rate = rate
end

function Pricer:remember(x)
  table.insert(self.history, x)
end

return Pricer
