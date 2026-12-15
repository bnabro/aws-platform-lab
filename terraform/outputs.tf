output "web_public_ip" {
  description = "Public IP of the web server"
  value       = aws_instance.web.public_ip
}

output "alb_dns_name" {
  description = "Public address of the load balancer"
  value       = aws_lb.web.dns_name
}