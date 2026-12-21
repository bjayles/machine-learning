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
