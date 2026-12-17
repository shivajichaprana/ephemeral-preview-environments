variable "namespace" {
  description = "Nonproduction canonical namespace, 1..12 characters; part of each stable preview identity."
  type        = string
  default     = "preview"
  nullable    = false

  validation {
    condition = (
      can(regex("^[a-z]([a-z0-9-]{0,10}[a-z0-9])?$", var.namespace)) &&
      !contains(["prod", "production", "live"], var.namespace)
    )
    error_message = "Namespace must be a canonical 1..12 character alias other than prod, production or live."
  }
}

variable "as_of" {
  description = "Explicit caller-supplied evaluation time in canonical UTC seconds; required for nonempty previews."
  type        = string
  default     = null

  validation {
    condition = var.as_of == null ? true : (
      can(regex("^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", var.as_of)) &&
      can(timeadd(var.as_of, "0s"))
    )
    error_message = "as_of must be a real UTC timestamp in YYYY-MM-DDTHH:MM:SSZ format, year 2000..2099."
  }
}

variable "previews" {
  description = "At most ten per-change preview requests. Map aliases are descriptive; project/change defines identity."
  type = map(object({
    project     = string
    change_id   = number
    revision    = string
    owner       = string
    size        = string
    created_at  = string
    ttl_minutes = number
  }))
  default  = {}
  nullable = false

  validation {
    condition = try(length(var.previews) <= 10 && alltrue([
      for alias, preview in var.previews : (
        can(regex("^[a-z]([a-z0-9-]{0,30}[a-z0-9])?$", alias)) &&
        can(regex("^[a-z]([a-z0-9-]{0,18}[a-z0-9])?$", preview.project)) &&
        can(regex("^[a-z]([a-z0-9-]{0,30}[a-z0-9])?$", preview.owner)) &&
        can(regex("^[0-9a-f]{40}$", preview.revision)) &&
        preview.change_id >= 1 && preview.change_id <= 999999 &&
        floor(preview.change_id) == preview.change_id &&
        contains(["small", "medium"], preview.size) &&
        preview.ttl_minutes >= 5 && preview.ttl_minutes <= 4320 &&
        floor(preview.ttl_minutes) == preview.ttl_minutes
      )
    ]), false)
    error_message = "Supply at most ten previews with canonical aliases/project/owner, full lowercase revision, integer change ID 1..999999, small/medium size, and integer TTL 5..4320 minutes."
  }

  validation {
    condition = try(length(distinct([
      for preview in values(var.previews) : "${preview.project}:${preview.change_id}"
    ])) == length(var.previews), false)
    error_message = "Only one preview may declare a given project/change pair, even under different map aliases."
  }

  validation {
    condition = try(alltrue([
      for preview in values(var.previews) : (
        can(regex("^20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z$", preview.created_at)) &&
        can(timeadd(preview.created_at, "0s"))
      )
    ]), false)
    error_message = "Each created_at must be a real canonical UTC-seconds timestamp, year 2000..2099."
  }
}
