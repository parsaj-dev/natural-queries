locals {
  use_registry = var.registry_username != ""
  # Container App secrets must be non-empty, so only create those that are set.
  api_secrets = { for k, v in {
    "groq-api-key"   = var.groq_api_key
    "google-api-key" = var.google_api_key
  } : k => v if v != "" }
}

resource "azurerm_resource_group" "main" {
  name     = var.resource_group_name
  location = var.location
}

resource "azurerm_log_analytics_workspace" "main" {
  name                = "nq-logs"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku                 = "PerGB2018"
  retention_in_days   = 30
}

resource "azurerm_container_app_environment" "main" {
  name                       = "nq-env"
  location                   = azurerm_resource_group.main.location
  resource_group_name        = azurerm_resource_group.main.name
  log_analytics_workspace_id = azurerm_log_analytics_workspace.main.id
}

resource "azurerm_container_app" "api" {
  name                         = "natural-queries-api"
  container_app_environment_id = azurerm_container_app_environment.main.id
  resource_group_name          = azurerm_resource_group.main.name
  revision_mode                = "Single"

  dynamic "registry" {
    for_each = local.use_registry ? [1] : []
    content {
      server               = "ghcr.io"
      username             = var.registry_username
      password_secret_name = "ghcr-password"
    }
  }

  dynamic "secret" {
    for_each = local.use_registry ? { "ghcr-password" = var.registry_password } : {}
    content {
      name  = secret.key
      value = secret.value
    }
  }

  dynamic "secret" {
    for_each = nonsensitive(keys(local.api_secrets))
    content {
      name  = secret
      value = local.api_secrets[secret]
    }
  }

  ingress {
    external_enabled = true
    target_port      = 8000
    transport        = "auto"

    traffic_weight {
      latest_revision = true
      percentage      = 100
    }
  }

  template {
    min_replicas = 0 # scale to zero: stays inside the free monthly grant
    max_replicas = 1

    container {
      name   = "api"
      image  = "${var.image_repository}:${var.image_tag}"
      cpu    = 0.25
      memory = "0.5Gi"

      env {
        name  = "ENVIRONMENT"
        value = var.environment
      }
      env {
        name  = "CORS_ORIGINS"
        value = var.cors_origins
      }
      dynamic "env" {
        for_each = nonsensitive(keys(local.api_secrets))
        content {
          name        = upper(replace(env.value, "-", "_"))
          secret_name = env.value
        }
      }

      liveness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"
      }
      readiness_probe {
        transport = "HTTP"
        port      = 8000
        path      = "/health"
      }
    }
  }
}
