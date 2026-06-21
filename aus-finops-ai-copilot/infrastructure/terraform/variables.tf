variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "ap-southeast-2"
}

variable "environment" {
  description = "Environment name (staging | production)"
  type        = string
  default     = "production"
}

variable "app_name" {
  description = "Application name prefix for all resources"
  type        = string
  default     = "aus-finops"
}

# ── Networking ────────────────────────────────────────────────────────────────

variable "vpc_cidr" {
  description = "CIDR block for the VPC"
  type        = string
  default     = "10.0.0.0/16"
}

variable "availability_zones" {
  description = "AZs to deploy into (minimum 2 for RDS Multi-AZ)"
  type        = list(string)
  default     = ["ap-southeast-2a", "ap-southeast-2b"]
}

# ── RDS ───────────────────────────────────────────────────────────────────────

variable "db_instance_class" {
  description = "RDS instance class"
  type        = string
  default     = "db.t4g.micro"
}

variable "db_allocated_storage" {
  description = "RDS allocated storage in GB"
  type        = number
  default     = 20
}

variable "db_name" {
  description = "PostgreSQL database name"
  type        = string
  default     = "copilot"
}

variable "db_username" {
  description = "PostgreSQL master username"
  type        = string
  default     = "copilot"
}

# ── ElastiCache ───────────────────────────────────────────────────────────────

variable "redis_node_type" {
  description = "ElastiCache node type"
  type        = string
  default     = "cache.t4g.small"
}

# ── ECS ───────────────────────────────────────────────────────────────────────

variable "api_cpu" {
  description = "ECS API task CPU units"
  type        = number
  default     = 512
}

variable "api_memory" {
  description = "ECS API task memory in MB"
  type        = number
  default     = 1024
}

variable "api_desired_count" {
  description = "Desired number of API tasks"
  type        = number
  default     = 2
}

variable "worker_cpu" {
  description = "ECS Worker task CPU units"
  type        = number
  default     = 1024
}

variable "worker_memory" {
  description = "ECS Worker task memory in MB"
  type        = number
  default     = 2048
}

variable "worker_desired_count" {
  description = "Desired number of Worker tasks"
  type        = number
  default     = 2
}

variable "api_image_uri" {
  description = "ECR image URI for the API service"
  type        = string
}

variable "worker_image_uri" {
  description = "ECR image URI for the Worker service"
  type        = string
}

variable "web_cpu" {
  description = "ECS Web task CPU units"
  type        = number
  default     = 512
}

variable "web_memory" {
  description = "ECS Web task memory in MB"
  type        = number
  default     = 1024
}

variable "web_desired_count" {
  description = "Desired number of Web tasks"
  type        = number
  default     = 2
}

variable "web_image_uri" {
  description = "ECR image URI for the Web service"
  type        = string
}

variable "domain_name" {
  description = "Primary domain name for the application"
  type        = string
  default     = "cyaufinancecomplaint.com"
}

variable "route53_zone_id" {
  description = "Route53 hosted zone id for domain_name"
  type        = string
  default     = "Z0297415LVOLRHVVQF0O"
}

variable "acm_certificate_arn" {
  description = "Optional ACM certificate ARN for the ALB HTTPS listener"
  type        = string
  default     = ""
}

variable "secret_key" {
  description = "JWT signing secret"
  type        = string
  sensitive   = true
}

variable "openai_api_key" {
  description = "OpenAI API key used by API and worker services"
  type        = string
  sensitive   = true
}
