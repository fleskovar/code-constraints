---@cdec stateless
local Pricer = {}
Pricer.__index = Pricer

function Pricer.new(rate)
  local self = setmetatable({}, Pricer)
  self.rate = rate
  return self
end

return Pricer
