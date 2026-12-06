terraform {
  required_version = "~> 1.13.11"

  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }

  backend "s3" {
    bucket       = "ist-os-tofu-state-ap-south-1"
    key          = "ist-os/terraform.tfstate"
    region       = "ap-south-1"
    encrypt      = true
    use_lockfile = true
  }

  encryption {
    key_provider "aws_kms" "state_key" {
      kms_key_id = var.kms_key_id
      region     = var.aws_region
    }

    method "aes_gcm" "state_method" {
      keys = key_provider.aws_kms.state_key
    }

    state {
      method   = method.aes_gcm.state_method
      enforced = true
    }

    plan {
      method   = method.aes_gcm.state_method
      enforced = true
    }
  }
}

provider "aws" {
  region = var.aws_region
}

provider "aws" {
  alias  = "dr"
  region = var.dr_region
}
