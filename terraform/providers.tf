provider "aws" {
  region = "us-east-2"
  default_tags {
    tags = {
      Project   = "aws-platform-lab"
      ManagedBy = "terraform"
    }
  }
}