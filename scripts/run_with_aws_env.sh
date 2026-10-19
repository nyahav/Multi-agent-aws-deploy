#!/usr/bin/env bash

set -euo pipefail

script_dir="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
root_dir="$(cd -- "$script_dir/.." && pwd)"

env_file="${AWS_ENV_FILE:-.env}"

if [[ $# -gt 0 && "$1" == "--env" ]]; then
  env_file="${2:-.env}"
  shift 2
fi

if [[ "$env_file" = /* ]]; then
  resolved_env="$env_file"
else
  resolved_env="$root_dir/$env_file"
fi

if [[ ! -f "$resolved_env" ]]; then
  echo "Missing env file: $resolved_env" >&2
  exit 1
fi

source "$script_dir/load_aws_env.sh"
load_aws_env "$env_file"

if [[ $# -gt 0 ]]; then
  exec "$@"
fi

exec bash
