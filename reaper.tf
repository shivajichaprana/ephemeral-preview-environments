variable "reaper_grace_seconds" {
  description = "Dry-run grace after expiry or after creation for a projected per-preview cap breach."
  type        = number
  default     = 300
  nullable    = false
  validation {
    condition     = var.reaper_grace_seconds >= 0 && var.reaper_grace_seconds <= 3600 && floor(var.reaper_grace_seconds) == var.reaper_grace_seconds
    error_message = "Reaper grace must be an integer 0..3600 seconds."
  }
}

variable "inventory_max_age_seconds" {
  description = "Synthetic inventory freshness lifetime; evidence is stale at equality."
  type        = number
  default     = 300
  nullable    = false
  validation {
    condition     = var.inventory_max_age_seconds >= 30 && var.inventory_max_age_seconds <= 900 && floor(var.inventory_max_age_seconds) == var.inventory_max_age_seconds
    error_message = "Inventory freshness lifetime must be an integer 30..900 seconds."
  }
}

output "reaper_plan" {
  description = "Raw context for local dry-run evaluation; no Lambda deployment, schedule, role or deletion is configured."
  value = {
    version           = local.declaration_version
    mode              = local.execution_mode
    namespace         = var.namespace
    as_of             = var.as_of
    execution_enabled = false
    policy = {
      cost_policy               = var.cost_policy
      grace_seconds             = var.reaper_grace_seconds
      inventory_max_age_seconds = var.inventory_max_age_seconds
    }
    environments = {
      for id, preview in local.environment_declarations : id => {
        preview_id  = id
        namespace   = preview.namespace
        project     = preview.project
        change_id   = preview.change_id
        revision    = preview.revision
        created_at  = preview.created_at
        ttl_minutes = preview.ttl_minutes
        expires_at  = preview.expires_at
        size        = preview.size
      }
    }
  }
}
