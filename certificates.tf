variable "certificate_validation_seconds" {
  description = "Declared DNS-validation review budget, in addition to one DNS TTL; not measured issuance time."
  type        = number
  default     = 120
  nullable    = false

  validation {
    condition = (
      var.certificate_validation_seconds >= 30 && var.certificate_validation_seconds <= 600 &&
      floor(var.certificate_validation_seconds) == var.certificate_validation_seconds
    )
    error_message = "Certificate validation budget must be an integer 30..600 seconds."
  }
}

locals {
  certificate_review_eligible = {
    for id, preview in local.environment_declarations : id => (
      local.dns_review_eligible[id] && try(
        timecmp(
          timeadd(local.decision_time, "${var.dns.ttl_seconds + var.certificate_validation_seconds}s"),
          preview.expires_at
        ) <= 0, false
      )
    )
  }

  certificate_declarations = {
    for id, preview in local.environment_declarations : id => {
      preview_id                = id
      namespace                 = preview.namespace
      revision                  = preview.revision
      subject_alternative_names = [local.dns_declarations[id].name]
      validation_method         = "DNS"
      dns_target                = local.dns_declarations[id].target
      dns_ttl_seconds           = var.dns.ttl_seconds
      validation_budget_seconds = var.certificate_validation_seconds
      preview_expires_at        = preview.expires_at
      eligible_for_review       = local.certificate_review_eligible[id]
      lifecycle_status          = preview.expired ? "expired" : (local.certificate_review_eligible[id] ? "eligible_for_review" : "insufficient_lifetime")
      challenge_records         = []
      validation_status         = "not_requested"
      issuance_status           = "not_requested"
      certificate_issued        = false
      tls_ready                 = false
      execution_enabled         = false
    }
  }
}

output "certificate_plan" {
  description = "Exact per-preview SAN and DNS-validation intent; no challenge, certificate, key or active TLS is produced."
  value = {
    version           = local.declaration_version
    mode              = local.execution_mode
    as_of             = var.as_of
    execution_enabled = false
    environments      = local.certificate_declarations
    review_candidates = sort([for id, eligible in local.certificate_review_eligible : id if eligible])
  }
}
