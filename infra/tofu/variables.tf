variable "aws_region" {
  description = "Primary AWS India region for IST OS stateful and compute resources."
  type        = string
  default     = "ap-south-1"

  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "Primary region MUST be ap-south-1 (Mumbai) per India data residency policy."
  }
}

variable "dr_region" {
  description = "Disaster recovery AWS India region for WAL and S3 CRR."
  type        = string
  default     = "ap-south-2"

  validation {
    condition     = var.dr_region == "ap-south-2"
    error_message = "DR region MUST be ap-south-2 (Hyderabad) per India data residency policy."
  }
}

variable "kms_key_id" {
  description = "AWS KMS key ARN or alias in ap-south-1 for OpenTofu client-side state encryption."
  type        = string
  default     = "alias/ist-os-tofu-state-ap-south-1"

  validation {
    condition     = length(trimspace(var.kms_key_id)) > 0
    error_message = "kms_key_id must be a non-empty AWS KMS key ID, ARN, or alias."
  }
}

variable "environment" {
  description = "Target deployment environment."
  type        = string
  default     = "dev"

  validation {
    condition     = contains(["dev", "staging", "prod"], var.environment)
    error_message = "environment must be one of: dev, staging, prod."
  }
}
