output "vpc_id" {
  value = aws_vpc.this.id
}

output "subnet_ids" {
  description = "Subnet IDs for each layer: public, private and data"
  value = {
    public  = [for zone in local.zones : aws_subnet.public[zone].id]
    private = [for zone in local.zones : aws_subnet.private[zone].id]
    data    = [for zone in local.zones : aws_subnet.data[zone].id]
  }
}
