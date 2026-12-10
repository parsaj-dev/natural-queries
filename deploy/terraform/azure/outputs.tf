output "fqdn" {
  description = "Public hostname of the Container App."
  value       = azurerm_container_app.api.ingress[0].fqdn
}

output "url" {
  description = "Public URL of the API."
  value       = "https://${azurerm_container_app.api.ingress[0].fqdn}"
}
