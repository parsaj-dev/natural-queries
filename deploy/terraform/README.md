# Natural Queries on Azure Container Apps (Terraform)

Runs the GHCR image on Azure Container Apps (consumption plan, 0.25 vCPU /
0.5 Gi, min 0 and max 1 replica) with a Log Analytics workspace, and a $1/month
cost limit. State lives in an Azure Storage account.

Files: `bootstrap/` (state storage, run once), `azure/` (the app).

**Status (2026-12-11):** applied for real from GitHub Actions in December 2026,
then torn down to keep the running cost at $0. The live API runs on Render.
The OIDC app registration and the `AZURE_*` repository variables are kept, so
running the one-time setup below again (state storage, then
`TF_STATE_STORAGE_ACCOUNT`) brings it back.

## Cost limit

`azure/budget.tf` sets a budget of `budget_amount` (default $1) on the resource
group. At 50% actual it emails `budget_email`; at 100% actual an action group
calls an Automation runbook (managed identity, Contributor on the resource group
only) that **stops the Container App**. Azure cost data lags up to ~24h, so this
is a near-hard cap, not an instant one. To bring the app back:

```sh
az rest --method post --url "https://management.azure.com/subscriptions/$SUB/resourceGroups/nq-rg/providers/Microsoft.App/containerApps/natural-queries-api/start?api-version=2024-10-02-preview"
```
(Tested 2026-12-10: the runbook stopped the app and this started it again.)
The runbook uses the ARM `stop` action (API `2024-10-02-preview`).

## One-time Azure setup

```sh
az login
SUB=$(az account show --query id -o tsv)
TENANT=$(az account show --query tenantId -o tsv)

# 1. State storage (local state, cents per month)
cd deploy/terraform/bootstrap
terraform init && terraform apply -var subscription_id=$SUB
terraform output -raw backend_hcl > ../azure/backend.hcl

# 2. App registration for GitHub Actions (OIDC, no stored secret)
APP_ID=$(az ad app create --display-name nq-github --query appId -o tsv)
az ad sp create --id $APP_ID
az ad app federated-credential create --id $APP_ID --parameters '{
  "name": "nq-main",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:parsaj-dev/natural-queries:ref:refs/heads/main",
  "audiences": ["api://AzureADTokenExchange"]}'
az ad app federated-credential create --id $APP_ID --parameters '{
  "name": "nq-pr",
  "issuer": "https://token.actions.githubusercontent.com",
  "subject": "repo:parsaj-dev/natural-queries:pull_request",
  "audiences": ["api://AzureADTokenExchange"]}'
# If the workflow job uses `environment: azure`, also add subject
# repo:parsaj-dev/natural-queries:environment:azure

# 3. Permissions, scoped to resource groups (not the subscription)
az group create -n nq-rg -l canadacentral
az role assignment create --assignee $APP_ID --role Owner \
  --scope /subscriptions/$SUB/resourceGroups/nq-rg   # Owner: Terraform assigns a role to the cost-guard identity
az role assignment create --assignee $APP_ID --role "Storage Blob Data Contributor" \
  --scope /subscriptions/$SUB/resourceGroups/nq-tfstate-rg

# 4. GitHub repository variables
gh variable set AZURE_CLIENT_ID --body $APP_ID
gh variable set AZURE_TENANT_ID --body $TENANT
gh variable set AZURE_SUBSCRIPTION_ID --body $SUB
gh variable set TF_STATE_STORAGE_ACCOUNT --body <storage account name from backend.hcl>
gh secret set BUDGET_EMAIL --body <your email>   # a secret, so public CI logs mask it
# optional secrets: GROQ_API_KEY, GOOGLE_API_KEY
```

The `azure` GitHub environment is referenced by the apply job; create it in
repo settings (optionally with required reviewers).

## Deploy from your machine

```sh
cd deploy/terraform/azure
cp terraform.tfvars.example terraform.tfvars   # edit; gitignored
terraform init -backend-config=backend.hcl
terraform plan && terraform apply
curl https://$(terraform output -raw fqdn)/health
```

Private GHCR package: set `registry_username` and `TF_VAR_registry_password`
(token with `read:packages`). Public packages need neither.

## From CI

Actions > "Azure deploy" > Run workflow builds and pushes the image tagged with
the commit SHA, then plans and applies with that tag. Pull requests run
`fmt`, `validate`, and `plan` (plan only when the Azure variables exist and the
PR is not from a fork).

## Checks without Azure

```sh
terraform fmt -check -recursive deploy/terraform
cd deploy/terraform/azure && terraform init -backend=false && terraform validate
```
