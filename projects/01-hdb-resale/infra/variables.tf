variable "first_image" {
  description = "The image the function is created with, pushed by hand once (README.md). CI deploys the releases."
  type        = string
  default     = "bootstrap"
}
