module Billing
using CdecRules

mutable struct Repo
    hits::Int
end

@stateless mode="init" deep=true struct Invoicer
    rate::Float64
    name::String
    repo::Repo
end
end
