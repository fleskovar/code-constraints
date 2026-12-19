local Out = {}
Out.__index = Out

function Out.new()
  return setmetatable({}, Out)
end
