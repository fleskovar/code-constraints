local models = require("orders.models")
local Receipt = models.Receipt

local CheckoutService = {}
CheckoutService.__index = CheckoutService

function CheckoutService:quick_receipt(total)
  return Receipt.new(total)
end

return CheckoutService
