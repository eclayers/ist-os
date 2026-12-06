variable "aws_region" {
  type = string
  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "valkey must reside in ap-south-1."
  }
}

variable "environment" {
  type = string
}

output "module_id" {
  value = "valkey-${var.environment}-${var.aws_region}"
}
