output "function_url" {
  description = "The demo's address: answers only requests signed by this account."
  value       = aws_lambda_function_url.demo.function_url
}

output "repository_url" {
  description = "Where images are pushed."
  value       = aws_ecr_repository.demo.repository_url
}

output "deploy_role_arn" {
  description = "The role the deploy workflow assumes."
  value       = aws_iam_role.deploy.arn
}

output "mlflow_tracking_uri" {
  description = "MLFLOW_TRACKING_URI for the laptop and the monthly job: the MLflow App's ARN."
  value       = aws_sagemaker_mlflow_app.tracking.arn
}

output "retrain_role_arn" {
  description = "The role the monthly retraining assumes."
  value       = aws_iam_role.retrain.arn
}

output "release_role_arn" {
  description = "The role the release workflow assumes."
  value       = aws_iam_role.release.arn
}

output "results_role_arns" {
  description = "The roles the two halves of the \"make results\" workflow assume."
  value       = { for half, role in aws_iam_role.results : half => role.arn }
}
