# IAM role the application pod assumes through IRSA (IAM roles for service accounts).
# Without it the pod has no AWS credentials and every Bedrock, Comprehend and S3 call fails.
# Annotate the Helm service account with the role ARN (output app_role_arn):
#   serviceAccount.annotations."eks.amazonaws.com/role-arn" = <app_role_arn>

data "aws_caller_identity" "current" {}

data "aws_iam_policy_document" "app_assume" {
  statement {
    actions = ["sts:AssumeRoleWithWebIdentity"]

    principals {
      type        = "Federated"
      identifiers = [module.eks.oidc_provider_arn]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:sub"
      values   = ["system:serviceaccount:${var.app_namespace}:${var.app_service_account}"]
    }

    condition {
      test     = "StringEquals"
      variable = "${module.eks.oidc_provider}:aud"
      values   = ["sts.amazonaws.com"]
    }
  }
}

data "aws_iam_policy_document" "app" {
  statement {
    sid = "Bedrock"
    actions = [
      "bedrock:InvokeModel",
      "bedrock:InvokeModelWithResponseStream",
      "bedrock:Retrieve",
      "bedrock:ApplyGuardrail",
      "bedrock:GetInferenceProfile",
    ]
    resources = ["*"]
  }

  statement {
    sid       = "Comprehend"
    actions   = ["comprehend:DetectSentiment"]
    resources = ["*"]
  }

  dynamic "statement" {
    for_each = compact([var.data_bucket, var.feedback_bucket])
    content {
      sid       = "S3${replace(title(replace(statement.value, "-", " ")), " ", "")}"
      actions   = ["s3:GetObject", "s3:PutObject", "s3:ListBucket"]
      resources = ["arn:aws:s3:::${statement.value}", "arn:aws:s3:::${statement.value}/*"]
    }
  }

  dynamic "statement" {
    for_each = var.review_lambda_name == "" ? [] : [var.review_lambda_name]
    content {
      sid       = "InvokeFeedbackLambda"
      actions   = ["lambda:InvokeFunction"]
      resources = ["arn:aws:lambda:${var.aws_region}:${data.aws_caller_identity.current.account_id}:function:${statement.value}"]
    }
  }
}

resource "aws_iam_role" "app" {
  name               = "${var.project_name}-${var.environment}-app"
  assume_role_policy = data.aws_iam_policy_document.app_assume.json
}

resource "aws_iam_role_policy" "app" {
  name   = "app-runtime"
  role   = aws_iam_role.app.id
  policy = data.aws_iam_policy_document.app.json
}
