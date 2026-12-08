---@cdec stateless(mode = "init", deep = true)
local Invoicer = {}
Invoicer.__index = Invoicer

function Invoicer.new(repo)
  local self = setmetatable({}, Invoicer)
  self.repo = repo
  return self
end

return Invoicer
