resource "aws_key_pair" "lab" {
  key_name   = "aws-platform-lab"
  public_key = file(pathexpand("~/.ssh/aws_lab.pub"))
}

data "aws_ami" "ubuntu" {
  most_recent = true
  owners      = ["099720109477"]

  filter {
    name   = "name"
    values = ["ubuntu/images/hvm-ssd-gp3/ubuntu-noble-24.04-amd64-server-*"]
  }
}