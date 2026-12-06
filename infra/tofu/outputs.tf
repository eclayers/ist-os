output "primary_region" {
  description = "Enforced primary AWS India region."
  value       = var.aws_region
}

output "dr_region" {
  description = "Enforced disaster recovery AWS India region."
  value       = var.dr_region
}

output "india_residency_modules" {
  description = "Validated AWS India infrastructure modules."
  value = {
    vpc_india   = module.vpc_india.module_id
    ecs         = module.ecs.module_id
    valkey      = module.valkey.module_id
    s3_crr      = module.s3_crr.module_id
    ec2_runners = module.ec2_runners.module_id
  }
}
