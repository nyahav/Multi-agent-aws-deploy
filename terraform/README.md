# AWS EKS Terraform project

This directory contains the Terraform scaffold for the Phase 4 decision to move the project toward AWS EKS.

## Chosen architecture

- Target platform: AWS EKS
- State backend: S3 remote state with DynamoDB locking
- Network and cluster foundation: official AWS Terraform modules for VPC and EKS
- Initial node group size: `t3.medium` to keep validation cost-efficient

## Minimal dev/test networking and cluster design

This project is intentionally scoped to a small AWS EKS design before any production expansion:

- VPC
  - 1 VPC
  - 3 public subnets
  - 3 private subnets
  - NAT gateway for private subnet internet egress
  - route tables and CIDR logic for cluster networking

- EKS
  - managed control plane
  - public endpoint enabled
  - IRSA enabled
  - managed node group
  - 2 worker nodes initially with `t3.medium`
  - small autoscaling range for dev/test workloads

- State and storage
  - S3 bucket for Terraform state
  - DynamoDB lock table
  - no extra production services yet

- Example deployment
  - single namespace
  - deployment manifest
  - service manifest
  - configmap/secret placeholders
  - readiness/liveness checks
  - app exposure via `ClusterIP` or `LoadBalancer` depending the environment stage

This network and cluster layout is the primary reference for the setup described in the project plan and should be treated as the canonical design for the current implementation target.

## Required prerequisites

1. Install Terraform on the workstation or CI runner.
2. Configure AWS credentials with permissions to create VPC/EKS/IAM resources.
3. Create the S3 bucket and DynamoDB table before the first `terraform init` if the backend is not already provisioned.

## Example backend setup

```bash
aws s3 mb s3://multi-agent-langgraph-terraform-state --region us-east-1
aws dynamodb create-table \
  --table-name multi-agent-langgraph-terraform-locks \
  --attribute-definitions AttributeName=LockID,AttributeType=S \
  --key-schema AttributeName=LockID,KeyType=HASH \
  --provisioned-throughput ReadCapacityUnits=5,WriteCapacityUnits=5 \
  --region us-east-1
```

## Typical workflow

```bash
cd terraform
terraform init
terraform plan
terraform apply
```

## Notes

- The state bucket and lock table names are intentionally explicit and should be adjusted to match the target AWS account and naming convention.
- The project is intentionally structured for a minimal EKS bootstrap and will be expanded once the final architecture is reviewed.
