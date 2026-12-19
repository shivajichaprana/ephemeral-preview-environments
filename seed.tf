variable "seed_fixture_id" {
  description = "Canonical synthetic fixture alias; binds each local seed declaration to one fixture."
  type        = string
  default     = "example-users"
  nullable    = false
  validation {
    condition     = can(regex("^[a-z]([a-z0-9-]{0,30}[a-z0-9])?$", var.seed_fixture_id))
    error_message = "Seed fixture ID must be a canonical 1..32 character alias."
  }
}

variable "seed_row_limit" {
  description = "Maximum synthetic records per preview loading plan; no database write is enabled."
  type        = number
  default     = 100
  nullable    = false
  validation {
    condition = (
      var.seed_row_limit >= 1 && var.seed_row_limit <= 100 && floor(var.seed_row_limit) == var.seed_row_limit
    )
    error_message = "Seed row limit must be an integer 1..100."
  }
}

output "seed_plan" {
  description = "Raw target bindings consumed by the local fixture loader, without a database or execution destination."
  value = {
    version           = local.declaration_version
    mode              = local.execution_mode
    as_of             = var.as_of
    execution_enabled = false
    environments = {
      for id, preview in local.environment_declarations : id => {
        preview_id        = id
        namespace         = preview.namespace
        project           = preview.project
        change_id         = preview.change_id
        revision          = preview.revision
        created_at        = preview.created_at
        ttl_minutes       = preview.ttl_minutes
        expires_at        = preview.expires_at
        fixture_id        = var.seed_fixture_id
        row_limit         = var.seed_row_limit
        lifecycle_status  = preview.lifecycle_status
        destination       = "local_report_only"
        execution_enabled = false
      }
    }
  }
}
