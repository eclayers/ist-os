variable "aws_region" {
  type = string
  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "vpc-india must reside in ap-south-1."
  }
}

variable "environment" {
  type = string
}

output "module_id" {
  value = "vpc-india-${var.environment}-${var.aws_region}"
}
