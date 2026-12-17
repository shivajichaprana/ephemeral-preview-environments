locals {
  declaration_version = 1
  execution_mode      = "declaration_only"
}

output "preview_metadata" {
  description = "Format and execution boundary for local preview declarations."
  value = {
    version           = local.declaration_version
    mode              = local.execution_mode
    execution_enabled = false
  }
}
