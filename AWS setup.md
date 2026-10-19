# AWS setup for this project

This project should use one source of truth for AWS values.

In simple terms:
- one developer fills a single .env file
- a loader script reads that file and exports the values into the current shell
- a tiny helper runs the desired command with those values already loaded
- Docker, Helm, Terraform, and Kubernetes all consume the same values from that environment
- no one hardcodes AWS secrets or IDs in multiple places

The idea is:
- local developer machine: uses AWS CLI profile + environment variables
- Docker: reads those values with --env-file or a preloaded shell environment
- Kubernetes: gets them from Helm values and Kubernetes secrets
- Terraform: reads the same AWS region, cluster values, and backend names from variables and env files
- Grafana and Prometheus: use the same naming and access values without hardcoded drift

The project now includes a simple loader script at [scripts/load_aws_env.sh](scripts/load_aws_env.sh) and a PowerShell equivalent at [scripts/load_aws_env.ps1](scripts/load_aws_env.ps1).

---

## 1) What to fill once in this file

Copy this template and replace the values with your own account data:

```bash
# AWS core settings
AWS_REGION=us-east-1
AWS_PROFILE=my-personal-profile
AWS_ACCOUNT_ID=123456789012

# EKS / Kubernetes
EKS_CLUSTER_NAME=multi-agent-langgraph-dev
EKS_NODE_INSTANCE_TYPE=t3.medium
EKS_NAMESPACE=default

# Terraform backend
TF_STATE_BUCKET=multi-agent-langgraph-terraform-state
TF_LOCK_TABLE=multi-agent-langgraph-terraform-locks

# Project-level AWS resource names
KNOWLEDGE_BASE_ID=your-kb-id
DATA_SOURCE_ID=your-data-source-id
DATA_BUCKET=your-data-bucket
FEEDBACK_BUCKET=your-feedback-bucket
FLOW_ARN=your-flow-arn
GUARDRAIL_ID=your-guardrail-id
GUARDRAIL_VERSION=1
LLM_MODEL_ID=us.amazon.nova-pro-v1:0

# Optional local dashboard credentials
GRAFANA_ADMIN_USER=admin
GRAFANA_ADMIN_PASSWORD=admin
PROMETHEUS_NAMESPACE=monitoring
```

Important:
- use your real AWS profile name from `aws configure --profile ...`
- never commit real secrets to git
- if you do not use a profile, you can replace `AWS_PROFILE` with real `AWS_ACCESS_KEY_ID` and `AWS_SECRET_ACCESS_KEY`, but the preferred method is the AWS profile

---

## 2) Load the values from one file

The supported pattern is:

```bash
# Bash / Git Bash
source ./scripts/load_aws_env.sh
load_aws_env .env
```

or:

```powershell
# PowerShell
. .\scripts\load_aws_env.ps1 -EnvFile .env
```

This script validates that the required AWS variables are present before the project continues. If a required value is empty or still set to a placeholder, the script exits with a clear failure message instead of failing later in Docker, Kubernetes, or Terraform.

### One-command helper

Use the helper script when you want to run a command with the AWS environment already loaded:

```bash
./scripts/run_with_aws_env.sh --env .env docker build -t multi-agent-langgraph:local .
./scripts/run_with_aws_env.sh --env .env helm upgrade --install demo ./helm/multi-agent-langgraph --namespace default --create-namespace
./scripts/run_with_aws_env.sh --env .env terraform -chdir=terraform init
```

PowerShell equivalent:

```powershell
.\scripts\run_with_aws_env.ps1 -EnvFile .env docker build -t multi-agent-langgraph:local .
.\scripts\run_with_aws_env.ps1 -EnvFile .env helm upgrade --install demo .\helm\multi-agent-langgraph --namespace default --create-namespace
.\scripts\run_with_aws_env.ps1 -EnvFile .env terraform -chdir=terraform init
```

This is the single-command pattern that keeps AWS startup simple for developers.

## 3) Why this is the right pattern

This project already follows a clean pattern in Python: environment variables are read centrally in [app/config.py](app/config.py).

That means we should keep the same pattern everywhere:
- app code reads environment variables
- Helm values pass environment variables into the app
- Kubernetes secrets store private values
- Terraform uses the same AWS values for region, cluster, and backend setup

The result is simple:
- one place defines the AWS identity
- all services read that identity consistently
- less duplication
- less confusion
- easier onboarding for new developers

---

## 3) How the values move across the project

### A. Local developer machine
The developer uses AWS CLI and shell variables:

```bash
aws configure --profile my-personal-profile
source ./scripts/load_aws_env.sh
load_aws_env .env
```

Then the app can read those values automatically through environment variables.

This is exactly how the project is already built in [app/config.py](app/config.py): it reads `AWS_REGION`, `AWS_PROFILE`, and other AWS values from the environment.

### B. Docker
Docker can receive the same values through an `.env` file or through a shell export before running the container.

Example:

```bash
source ./scripts/load_aws_env.sh
load_aws_env .env

docker build -t multi-agent-langgraph:local .
docker run --env-file .env -p 8080:8080 multi-agent-langgraph:local
```

This keeps Docker aligned with the same AWS configuration instead of embedding secret values inside the image.

### C. Kubernetes / Helm
The Helm chart in [helm/multi-agent-langgraph/values.yaml](helm/multi-agent-langgraph/values.yaml) already separates:
- normal app config in `env`
- secret values in `secret`

This is the correct pattern:
- non-secret config goes into `env`
- AWS-specific IDs and secret-like values go into `secret`

Example mapping:

```yaml
env:
  AWS_REGION: "us-east-1"
  API_TITLE: "Multi-Agent Customer Support API"

secret:
  AWS_PROFILE: ""
  KNOWLEDGE_BASE_ID: ""
  DATA_BUCKET: ""
  FLOW_ARN: ""
```

A developer fills the real values once in their local environment, and then the cluster receives those values with Helm or Kubernetes secrets.

### D. Terraform
Terraform should use the same values for:
- AWS region
- cluster name
- VPC and EKS names
- remote state bucket
- DynamoDB lock table

Example mapping in Terraform:

```hcl
provider "aws" {
  region = var.aws_region
}

terraform {
  backend "s3" {
    bucket         = "multi-agent-langgraph-terraform-state"
    key            = "eks/dev/terraform.tfstate"
    region         = "us-east-1"
    dynamodb_table = "multi-agent-langgraph-terraform-locks"
  }
}
```

This way, the developer updates one set of names and the Terraform setup stays consistent with the cluster and state backend they are using.

Typical pattern:

```bash
source ./scripts/load_aws_env.sh
load_aws_env .env

terraform init
terraform plan -var="aws_region=$AWS_REGION" -var="cluster_name=$EKS_CLUSTER_NAME"
```

### E. Prometheus and Grafana
These tools mostly need connection and naming details, not raw AWS credentials.

For local lab use, the important values are:
- `PROMETHEUS_NAMESPACE=monitoring`
- `GRAFANA_ADMIN_USER=admin`
- `GRAFANA_ADMIN_PASSWORD=admin`

These are not AWS credentials, but they are still part of the environment variables and should be managed in a single place for consistency.

---

## 4) The single-file rule

Every developer should follow this rule:

- do not paste AWS IDs or secrets into random files
- do not duplicate the same values across Docker, Helm, and Terraform
- do not keep credentials in code comments or hardcoded in config files

Instead:
1. Fill the values in this file
2. export them in your shell
3. let the app, Terraform, Docker, and Kubernetes read those values

---

## 5) Example developer flow

```bash
# 1. Open this file and fill your personal AWS values
# 2. Load them in the shell
set -a
source ./aws.env
set +a

# 3. Verify AWS access
aws sts get-caller-identity

# 4. Connect to EKS
aws eks update-kubeconfig --region "$AWS_REGION" --name "$EKS_CLUSTER_NAME"

# 5. Run local app or deploy with Helm
helm upgrade --install demo ./helm/multi-agent-langgraph --namespace default --create-namespace
```

This is the clean pattern: the project uses the same variables everywhere.

---

## 6) Best-practice summary

Use this approach:
- `AWS_PROFILE` for local AWS identity
- `AWS_REGION` for all AWS operations
- `EKS_CLUSTER_NAME` for cluster access
- `TF_STATE_BUCKET` and `TF_LOCK_TABLE` for Terraform state safety
- `KNOWLEDGE_BASE_ID`, `DATA_BUCKET`, `FLOW_ARN`, etc. for app runtime
- `GRAFANA_ADMIN_USER` and `GRAFANA_ADMIN_PASSWORD` for local observability access

This gives every developer a predictable model:
- enter their own AWS information once
- everything else inherits it from the environment

---

## 7) Final rule

If a new developer wants to run this project on their own AWS account, they should only need to edit this file and then load it into their shell.

That is the real simplification:
- single file for personal setup
- shared environment variables across the whole system
- consistent AWS wiring across local work, Docker, Helm, Kubernetes, and Terraform
