output "alb_dns_name" {
  description = "ALB DNS name — point your domain's CNAME here"
  value       = aws_lb.main.dns_name
}

output "rds_endpoint" {
  description = "RDS instance endpoint"
  value       = aws_db_instance.main.endpoint
  sensitive   = true
}

output "redis_endpoint" {
  description = "ElastiCache primary endpoint"
  value       = aws_elasticache_replication_group.redis.primary_endpoint_address
  sensitive   = true
}

output "documents_bucket" {
  description = "S3 documents bucket name"
  value       = aws_s3_bucket.documents.id
}

output "attachments_bucket" {
  description = "S3 attachments bucket name"
  value       = aws_s3_bucket.attachments.id
}

output "ecs_cluster_name" {
  description = "ECS cluster name"
  value       = aws_ecs_cluster.main.name
}

output "db_secret_arn" {
  description = "Secrets Manager ARN for DATABASE_URL"
  value       = aws_secretsmanager_secret.db_url.arn
}

output "application_url" {
  description = "Primary application URL"
  value       = var.acm_certificate_arn == "" ? "http://${var.domain_name}" : "https://${var.domain_name}"
}

output "api_url" {
  description = "API base URL"
  value       = var.acm_certificate_arn == "" ? "http://${var.domain_name}/api/v1" : "https://${var.domain_name}/api/v1"
}
