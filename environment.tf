locals {
  size_profiles = {
    small  = { cpu_millicores = 250, memory_mib = 512, replicas = 1 }
    medium = { cpu_millicores = 500, memory_mib = 1024, replicas = 1 }
  }

  # The fallback only makes the empty default root evaluable; nonempty input
  # requires an explicit as_of through the output precondition below.
  decision_time = coalesce(var.as_of, "2000-01-01T00:00:00Z")

  requested_previews = {
    for alias, preview in var.previews : alias => try({
      id          = "${var.namespace}-${preview.project}-pr-${preview.change_id}"
      project     = preview.project
      change_id   = preview.change_id
      revision    = preview.revision
      owner       = preview.owner
      created_at  = preview.created_at
      ttl_minutes = preview.ttl_minutes
      expires_at  = local.expires_at_by_alias[alias]
      size        = preview.size
      capacity    = local.size_profiles[preview.size]
    }, null)
  }

  environment_declarations = {
    for preview in values(local.requested_previews) : preview.id => {
      id                = preview.id
      project           = preview.project
      change_id         = preview.change_id
      revision          = preview.revision
      owner             = preview.owner
      namespace         = var.namespace
      environment_kind  = "preview"
      size              = preview.size
      capacity          = preview.capacity
      created_at        = preview.created_at
      ttl_minutes       = preview.ttl_minutes
      expires_at        = preview.expires_at
      expired           = try(timecmp(local.decision_time, preview.expires_at) >= 0, true)
      lifecycle_status  = try(timecmp(local.decision_time, preview.expires_at) >= 0, true) ? "expired" : "eligible_for_review"
      execution_enabled = false
    } if preview != null
  }
}

output "preview_plan" {
  description = "All declared previews and their TTL status. Eligibility is a local model, not provisioning authorization."
  value = {
    version           = local.declaration_version
    mode              = local.execution_mode
    as_of             = var.as_of
    execution_enabled = false
    requested_count   = length(var.previews)
    active_count      = length(local.active_preview_ids)
    expired_count     = length(local.expired_preview_ids)
    environments      = local.environment_declarations
    review_candidates = local.active_preview_ids
    expired_ids       = local.expired_preview_ids
  }

  precondition {
    condition     = length(var.previews) == 0 || var.as_of != null
    error_message = "Nonempty preview requests require an explicit as_of decision time."
  }

  precondition {
    condition = try(alltrue([
      for preview in values(var.previews) : timecmp(preview.created_at, local.decision_time) <= 0
    ]), false)
    error_message = "Preview creation cannot be later than the declared decision time."
  }
}
