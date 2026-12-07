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

variable "firecracker_version" {
  type    = string
  default = "1.18"
}

variable "forgejo_runner_version" {
  type    = string
  default = "13.1"
}

variable "instance_type" {
  type    = string
  default = "c6i.metal"
}

output "module_id" {
  value = "ec2-runners-${var.environment}-${var.aws_region}"
}

output "sandbox_profile" {
  value = {
    firecracker_version    = var.firecracker_version
    forgejo_runner_version = var.forgejo_runner_version
    instance_type          = var.instance_type
    vcpu_count             = 2
    mem_size_mib           = 2048
    hard_kill_seconds      = 90
    egress_policy          = "default-deny-except-internal-mirror"
  }
}
