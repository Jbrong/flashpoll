locals {
  tags = {
    Project     = "flashpoll"
    Environment = var.environment
    ManagedBy   = "terraform"
  }
}

provider "aws" {
  region = var.aws_region
  default_tags {
    tags = local.tags
  }
}

# CloudFront only accepts ACM certificates from us-east-1.
provider "aws" {
  alias  = "us_east_1"
  region = "us-east-1"
  default_tags {
    tags = local.tags
  }
}

# Manages DNS records in the existing Cloudflare zone. Reads the API token from
# CLOUDFLARE_API_TOKEN (Zone > DNS > Edit and Zone > Zone > Read, for this zone only).
provider "cloudflare" {}
