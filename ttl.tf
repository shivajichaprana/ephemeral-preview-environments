locals {
  expires_at_by_alias = {
    for alias, preview in var.previews : alias => try(
      timeadd(preview.created_at, "${preview.ttl_minutes * 60}s"), null
    )
  }

  # Expiry is anchored to supplied creation time, never timestamp() or a code
  # revision. Equality is expired. This classification schedules no cleanup.
  active_preview_ids = sort([
    for id, preview in local.environment_declarations : id if !preview.expired
  ])
  expired_preview_ids = sort([
    for id, preview in local.environment_declarations : id if preview.expired
  ])
}
