# EKS example deployment

This directory contains a minimal example deployment for the project inside a Kubernetes cluster.

## Purpose

This is intentionally simple and dev/test-oriented. It proves that the app can run inside a Kubernetes workload and expose endpoints such as `/health`, `/ready`, and `/ask` using standard Kubernetes primitives.

## Files

- `namespace.yaml` — creates the namespace
- `configmap.yaml` — environment values and non-secret configuration
- `secret.yaml` — secret placeholders for AWS and app-specific settings
- `deployment.yaml` — deploys the app with health checks
- `service.yaml` — exposes the app inside the cluster

## Notes

- This example assumes the image `multi-agent-langgraph:local` is available to the cluster.
- In a real AWS EKS environment, the image would normally come from ECR instead of a local image.
- This is intentionally minimal and not a full production-ready ingress or service mesh setup.
- These manifests are valid for local review and non-AWS design validation, but a live AWS EKS apply still requires an active AWS account, billing, and IAM permissions.

## Example usage

```bash
kubectl apply -f namespace.yaml
kubectl apply -f configmap.yaml
kubectl apply -f secret.yaml
kubectl apply -f deployment.yaml
kubectl apply -f service.yaml
kubectl get pods -n multi-agent-eks
kubectl get svc -n multi-agent-eks
```
