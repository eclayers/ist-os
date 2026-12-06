variable "aws_region" {
  type = string
  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "s3-crr primary must reside in ap-south-1."
  }
}

variable "dr_region" {
  type = string
  validation {
    condition     = var.dr_region == "ap-south-2"
    error_message = "s3-crr DR replica must reside in ap-south-2."
  }
}

variable "environment" {
  type = string
}

output "module_id" {
  value = "s3-crr-${var.environment}-${var.aws_region}-to-${var.dr_region}"
}
