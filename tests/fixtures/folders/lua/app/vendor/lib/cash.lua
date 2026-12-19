local Cash = {}
Cash.__index = Cash

function Cash.new()
  return setmetatable({}, Cash)
end

return Cash
