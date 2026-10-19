variable "aws_region" {
  description = "AWS region for the EKS cluster and shared resources."
  type        = string
  default     = "us-east-1"
}

variable "project_name" {
  description = "Project name to use in tags and resource names."
  type        = string
  default     = "multi-agent-langgraph"
}

variable "environment" {
  description = "Environment name for this deployment."
  type        = string
  default     = "dev"
}

variable "vpc_cidr" {
  description = "CIDR block for the VPC used by the EKS cluster."
  type        = string
  default     = "10.10.0.0/16"
}

variable "cluster_version" {
  description = "EKS Kubernetes version."
  type        = string
  default     = "1.29"
}

variable "node_instance_type" {
  description = "EC2 instance type for the managed node group."
  type        = string
  default     = "t3.medium"
}

variable "desired_capacity" {
  description = "Desired number of nodes in the EKS managed node group."
  type        = number
  default     = 2
}

variable "max_capacity" {
  description = "Maximum number of nodes in the EKS managed node group."
  type        = number
  default     = 3
}

variable "min_capacity" {
  description = "Minimum number of nodes in the EKS managed node group."
  type        = number
  default     = 1
}
