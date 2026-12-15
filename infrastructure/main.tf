locals {
  name = "flashpoll-${var.environment}"
  # prod lives in the default workspace; every other environment in its own workspace.
  expected_workspace = var.environment == "prod" ? "default" : var.environment
}

# Refuse to plan staging variables against prod state, or the other way round.
resource "terraform_data" "workspace_guard" {
  lifecycle {
    precondition {
      condition     = terraform.workspace == local.expected_workspace
      error_message = "environment = \"${var.environment}\" must be planned in workspace \"${local.expected_workspace}\", not \"${terraform.workspace}\". Run: terraform workspace select ${local.expected_workspace}"
    }
  }
}

module "data" {
  source = "./modules/dynamodb"

  name_prefix         = local.name
  deletion_protection = var.table_deletion_protection
  billing_mode        = var.dynamodb_billing_mode
  capacity            = var.dynamodb_capacity
}

# Shared secret CloudFront adds to every API request; the API rejects requests without it,
# so it can't be called around CloudFront (docs/spec.md, 4.2).
resource "random_password" "origin_verify" {
  length  = 48
  special = false
}

module "api" {
  source = "./modules/api"

  name_prefix          = local.name
  lambda_zip_path      = var.lambda_zip_path
  app_url              = "https://${var.domain_name}"
  polls_table          = module.data.polls_table
  votes_table          = module.data.votes_table
  boards_table         = module.data.boards_table
  origin_verify_secret = random_password.origin_verify.result
  log_retention_days   = var.log_retention_days
}

module "site" {
  source = "./modules/site"
  providers = {
    aws           = aws
    aws.us_east_1 = aws.us_east_1
    cloudflare    = cloudflare
  }

  name_prefix          = local.name
  domain_name          = var.domain_name
  zone_name            = var.zone_name == "" ? var.domain_name : var.zone_name
  include_www          = var.include_www
  api_domain           = module.api.api_domain
  origin_verify_secret = random_password.origin_verify.result
}

resource "aws_budgets_budget" "monthly" {
  count = var.budget_alert_email == "" ? 0 : 1

  name         = "${local.name}-monthly"
  budget_type  = "COST"
  limit_amount = tostring(var.monthly_budget_usd)
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  # "Zero spend" alert: any actual charge at all means something left the free tier.
  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 0.01
    threshold_type             = "ABSOLUTE_VALUE"
    notification_type          = "ACTUAL"
    subscriber_email_addresses = [var.budget_alert_email]
  }

  notification {
    comparison_operator        = "GREATER_THAN"
    threshold                  = 100
    threshold_type             = "PERCENTAGE"
    notification_type          = "FORECASTED"
    subscriber_email_addresses = [var.budget_alert_email]
  }
}
