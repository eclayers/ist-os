module "vpc_india" {
  source      = "./modules/vpc-india"
  aws_region  = var.aws_region
  environment = var.environment
}

module "ecs" {
  source      = "./modules/ecs"
  aws_region  = var.aws_region
  environment = var.environment
}

module "valkey" {
  source      = "./modules/valkey"
  aws_region  = var.aws_region
  environment = var.environment
}

module "s3_crr" {
  source      = "./modules/s3-crr"
  aws_region  = var.aws_region
  dr_region   = var.dr_region
  environment = var.environment
}

module "ec2_runners" {
  source      = "./modules/ec2-runners"
  aws_region  = var.aws_region
  environment = var.environment
}
