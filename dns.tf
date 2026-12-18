variable "dns" {
  description = "Reserved .invalid DNS declaration zones and bounded TTL; no resolver or DNS provider is connected."
  type = object({
    zone        = string
    target_zone = string
    ttl_seconds = number
  })
  default = {
    zone        = "previews.example.invalid"
    target_zone = "ingress.example.invalid"
    ttl_seconds = 60
  }
  nullable = false

  validation {
    condition = try(alltrue([
      for zone in [var.dns.zone, var.dns.target_zone] : (
        length(zone) <= 209 && endswith(zone, ".invalid") &&
        alltrue([
          for label in split(".", zone) : can(regex("^[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?$", label))
        ])
      )
    ]), false)
    error_message = "DNS zones must be canonical lowercase ASCII names ending in .invalid, labels 1..63 characters, total at most 209 characters."
  }

  validation {
    condition     = try(var.dns.zone != var.dns.target_zone, false)
    error_message = "DNS record and target zones must differ to prevent self-referential CNAME declarations."
  }

  validation {
    condition = try(
      var.dns.ttl_seconds >= 30 && var.dns.ttl_seconds <= 300 &&
      floor(var.dns.ttl_seconds) == var.dns.ttl_seconds, false
    )
    error_message = "DNS TTL must be an integer 30..300 seconds."
  }
}

locals {
  dns_review_eligible = {
    for id, preview in local.environment_declarations : id => (
      !preview.expired && try(
        timecmp(timeadd(local.decision_time, "${var.dns.ttl_seconds}s"), preview.expires_at) <= 0,
        false
      )
    )
  }

  dns_declarations = {
    for id, preview in local.environment_declarations : id => {
      preview_id          = id
      namespace           = preview.namespace
      revision            = preview.revision
      name                = "${id}.${var.dns.zone}"
      type                = "CNAME"
      target              = "${id}.${var.dns.target_zone}"
      ttl_seconds         = var.dns.ttl_seconds
      expires_at          = preview.expires_at
      eligible_for_review = local.dns_review_eligible[id]
      lifecycle_status    = preview.expired ? "expired" : (local.dns_review_eligible[id] ? "eligible_for_review" : "insufficient_lifetime")
      record_created      = false
      resolution_verified = false
      execution_enabled   = false
    }
  }
}

output "dns_plan" {
  description = "Per-preview CNAME declarations and time-qualified review candidates, without DNS operations."
  value = {
    version           = local.declaration_version
    mode              = local.execution_mode
    as_of             = var.as_of
    execution_enabled = false
    environments      = local.dns_declarations
    review_candidates = sort([for id, eligible in local.dns_review_eligible : id if eligible])
  }

  precondition {
    condition = alltrue([
      for record in values(local.dns_declarations) : (
        length(record.name) <= 253 && length(record.target) <= 253 && record.name != record.target
      )
    ])
    error_message = "Generated DNS names must fit 253 ASCII characters and cannot point to themselves."
  }
}
