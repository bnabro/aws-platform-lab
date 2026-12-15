terraform {
  backend "s3" {
    bucket       = "aws-platform-lab-tfstate-5ba53986"
    key          = "aws-platform-lab/terraform.tfstate"
    region       = "us-east-2"
    encrypt      = true
    use_lockfile = true
  }
}