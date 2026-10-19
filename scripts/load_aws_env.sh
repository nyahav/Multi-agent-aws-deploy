#!/usr/bin/env bash

load_aws_env() {
  local env_file="${1:-.env}"
  local script_dir
  script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
  local resolved_env

  if [[ "$env_file" = /* ]]; then
    resolved_env="$env_file"
  else
    resolved_env="$script_dir/../$env_file"
  fi

  if [[ ! -f "$resolved_env" ]]; then
    echo "Missing env file: $resolved_env" >&2
    return 1
  fi

  local line key value
  while IFS= read -r line || [[ -n "$line" ]]; do
    line="${line%$'\r'}"
    [[ -z "${line//[[:space:]]/}" ]] && continue
    [[ "$line" =~ ^[[:space:]]*# ]] && continue

    key="${line%%=*}"
    value="${line#*=}"
    key="${key//[$'\t\r\n']/}"
    value="${value//[$'\t\r\n']/}"
    value="${value#\"}"
    value="${value%\"}"
    value="${value#\'}"
    value="${value%\'}"
    value="${value# }"
    value="${value% }"

    if [[ -n "$key" ]]; then
      export "$key=$value"
    fi
  done < "$resolved_env"

  local required=(
    AWS_REGION
    AWS_PROFILE
    AWS_ACCOUNT_ID
    EKS_CLUSTER_NAME
    EKS_NAMESPACE
    TF_STATE_BUCKET
    TF_LOCK_TABLE
    KNOWLEDGE_BASE_ID
    DATA_SOURCE_ID
    DATA_BUCKET
    FEEDBACK_BUCKET
    FLOW_ARN
    GUARDRAIL_ID
    LLM_MODEL_ID
    GRAFANA_ADMIN_USER
    GRAFANA_ADMIN_PASSWORD
  )

  local missing=()
  for var in "${required[@]}"; do
    value="${!var:-}"
    if [[ -z "$value" || "$value" == "your-"* || "$value" == "your_"* || "$value" == "replace-me" || "$value" == "change-me" ]]; then
      missing+=("$var")
    fi
  done

  if [[ ${#missing[@]} -gt 0 ]]; then
    echo "Missing or placeholder values: ${missing[*]}" >&2
    return 1
  fi

  export AWS_REGION AWS_PROFILE AWS_ACCOUNT_ID EKS_CLUSTER_NAME EKS_NAMESPACE \
    TF_STATE_BUCKET TF_LOCK_TABLE KNOWLEDGE_BASE_ID DATA_SOURCE_ID DATA_BUCKET \
    FEEDBACK_BUCKET FLOW_ARN GUARDRAIL_ID LLM_MODEL_ID GRAFANA_ADMIN_USER \
    GRAFANA_ADMIN_PASSWORD

  echo "AWS environment loaded from $resolved_env"
  echo "AWS_PROFILE=$AWS_PROFILE"
  echo "AWS_REGION=$AWS_REGION"
  echo "EKS_CLUSTER_NAME=$EKS_CLUSTER_NAME"
  echo "TF_STATE_BUCKET=$TF_STATE_BUCKET"
}

if [[ "${BASH_SOURCE[0]}" == "${0}" ]]; then
  load_aws_env "${1:-.env}"
fi
