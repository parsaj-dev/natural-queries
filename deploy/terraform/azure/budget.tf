# Cost LIMIT: a $1/month budget on the resource group. At 50% it emails; at
# 100% (actual) an action group runs an Automation runbook that STOPS the
# Container App. Cost data lags up to ~24h, so this is a near-hard cap.

resource "azurerm_automation_account" "guard" {
  name                = "nq-cost-guard"
  location            = azurerm_resource_group.main.location
  resource_group_name = azurerm_resource_group.main.name
  sku_name            = "Basic" # 500 free job minutes per month

  identity {
    type = "SystemAssigned"
  }
}

# Contributor on this resource group only (not the subscription).
resource "azurerm_role_assignment" "guard" {
  scope                = azurerm_resource_group.main.id
  role_definition_name = "Contributor"
  principal_id         = azurerm_automation_account.guard.identity[0].principal_id
}

resource "azurerm_automation_runbook" "stop_app" {
  name                    = "stop-container-app"
  location                = azurerm_resource_group.main.location
  resource_group_name     = azurerm_resource_group.main.name
  automation_account_name = azurerm_automation_account.guard.name
  runbook_type            = "PowerShell"
  log_verbose             = false
  log_progress            = false

  content = <<-EOT
    # Stops the Container App via the ARM "stop" action, using the account's
    # managed identity. Restart later with the ARM start action (see README)
    Connect-AzAccount -Identity | Out-Null
    $id = "${azurerm_container_app.api.id}"
    $r = Invoke-AzRestMethod -Method POST -Path "$id/stop?api-version=2024-10-02-preview"
    if ($r.StatusCode -ge 300) { throw "Stop failed: $($r.StatusCode) $($r.Content)" }
    Write-Output "Stopped $id"
  EOT
}

resource "time_static" "now" {}

resource "azurerm_automation_webhook" "stop_app" {
  name                    = "budget-stop"
  resource_group_name     = azurerm_resource_group.main.name
  automation_account_name = azurerm_automation_account.guard.name
  runbook_name            = azurerm_automation_runbook.stop_app.name
  expiry_time             = timeadd(time_static.now.rfc3339, "8760h")
}

resource "azurerm_monitor_action_group" "budget" {
  name                = "nq-budget-ag"
  resource_group_name = azurerm_resource_group.main.name
  short_name          = "nqbudget"

  automation_runbook_receiver {
    name                    = "stop-app"
    automation_account_id   = azurerm_automation_account.guard.id
    runbook_name            = azurerm_automation_runbook.stop_app.name
    webhook_resource_id     = azurerm_automation_webhook.stop_app.id
    is_global_runbook       = false
    service_uri             = azurerm_automation_webhook.stop_app.uri
    use_common_alert_schema = true
  }
}

resource "azurerm_consumption_budget_resource_group" "main" {
  name              = "nq-monthly"
  resource_group_id = azurerm_resource_group.main.id
  amount            = var.budget_amount
  time_grain        = "Monthly"

  time_period {
    start_date = var.budget_start_date
  }

  notification {
    enabled        = true
    threshold      = 50
    threshold_type = "Actual"
    operator       = "GreaterThan"
    contact_emails = [var.budget_email]
  }

  notification {
    enabled        = true
    threshold      = 100
    threshold_type = "Actual"
    operator       = "GreaterThan"
    contact_groups = [azurerm_monitor_action_group.budget.id]
    contact_emails = [var.budget_email]
  }
}
