variable "aws_region" {
  description = "AWS region for the EKS cluster and shared resources. Use a region where Bedrock and Comprehend are available."
  type        = string
  default     = "eu-west-1"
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
  default     = "1.35"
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

variable "app_namespace" {
  description = "Kubernetes namespace the application is installed in."
  type        = string
  default     = "default"
}

variable "app_service_account" {
  description = "Service account the app pod runs as. The Helm chart names it <release>-sa."
  type        = string
  default     = "multi-agent-langgraph-sa"
}

variable "data_bucket" {
  description = "Knowledge-base source bucket the app may read and write (DATA_BUCKET). Empty skips the S3 statement."
  type        = string
  default     = ""
}

variable "feedback_bucket" {
  description = "Feedback bucket for pending reviews and reviewer answers (FEEDBACK_BUCKET). Empty skips the S3 statement."
  type        = string
  default     = ""
}

variable "review_lambda_name" {
  description = "Feedback Lambda the reviewer endpoint invokes (REVIEW_LAMBDA_NAME). Empty skips the Lambda statement."
  type        = string
  default     = ""
}
