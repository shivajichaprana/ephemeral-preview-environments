variable "cost_policy" {
  description = "Caller-declared example rates and review caps in micro-USD, not live prices or measured spend."
  type = object({
    hourly_rate_microusd     = object({ small = number, medium = number })
    per_preview_cap_microusd = number
    fleet_cap_microusd       = number
  })
  default = {
    hourly_rate_microusd     = { small = 10000, medium = 20000 }
    per_preview_cap_microusd = 500000
    fleet_cap_microusd       = 2000000
  }
  nullable = false
  validation {
    condition = try(alltrue([
      for amount in [var.cost_policy.hourly_rate_microusd.small, var.cost_policy.hourly_rate_microusd.medium, var.cost_policy.per_preview_cap_microusd, var.cost_policy.fleet_cap_microusd] :
      amount >= 1 && amount <= 1000000000 && floor(amount) == amount
    ]), false)
    error_message = "Example hourly rates and review caps must be integers 1..1000000000 micro-USD."
  }
}

locals {
  lifetime_estimates_microusd = {
    for id, preview in local.environment_declarations : id => ceil(
      var.cost_policy.hourly_rate_microusd[preview.size] * preview.ttl_minutes / 60
    )
  }
  fleet_estimate_microusd = sum(concat([0], values(local.lifetime_estimates_microusd)))
}

output "budget_plan" {
  description = "Full declared-lifetime estimates for every request, including expired requests; caps do not enforce cloud billing."
  value = {
    version                  = local.declaration_version
    currency_unit            = "micro_usd"
    costs_observed           = false
    execution_enabled        = false
    policy                   = var.cost_policy
    lifetime_estimates       = local.lifetime_estimates_microusd
    fleet_estimate_microusd  = local.fleet_estimate_microusd
    fleet_at_or_above_cap    = local.fleet_estimate_microusd >= var.cost_policy.fleet_cap_microusd
    previews_at_or_above_cap = sort([for id, amount in local.lifetime_estimates_microusd : id if amount >= var.cost_policy.per_preview_cap_microusd])
  }
}
