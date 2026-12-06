variable "aws_region" {
  type = string
  validation {
    condition     = var.aws_region == "ap-south-1"
    error_message = "ec2-runners must reside in ap-south-1."
  }
}

variable "environment" {
  type = string
}

output "module_id" {
  value = "ec2-runners-${var.environment}-${var.aws_region}"
}
