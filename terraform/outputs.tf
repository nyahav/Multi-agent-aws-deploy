output "cluster_name" {
  description = "EKS cluster name."
  value       = module.eks.cluster_name
}

output "cluster_endpoint" {
  description = "EKS API endpoint."
  value       = module.eks.cluster_endpoint
}

output "cluster_arn" {
  description = "ARN of the EKS cluster."
  value       = module.eks.cluster_arn
}

output "vpc_id" {
  description = "VPC ID created for the cluster."
  value       = module.vpc.vpc_id
}

output "private_subnet_ids" {
  description = "Private subnet IDs used by the cluster."
  value       = module.vpc.private_subnets
}

output "kubeconfig_command" {
  description = "Command used to update kubeconfig after the cluster is created."
  value       = "aws eks update-kubeconfig --region ${var.aws_region} --name ${module.eks.cluster_name}"
}

output "app_role_arn" {
  description = "IAM role for the app pod (IRSA). Set it as the service account annotation eks.amazonaws.com/role-arn."
  value       = aws_iam_role.app.arn
}
