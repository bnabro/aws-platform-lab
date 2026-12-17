module "network" {
  source = "../../modules/network"

  name = "platform-dev"
  nat  = "none" # nothing here needs to call out yet, and NAT is the biggest fixed cost
}

module "database" {
  source = "../../modules/postgres"

  name       = "brain-on-gain-dev"
  vpc_id     = module.network.vpc_id
  subnet_ids = module.network.subnet_ids.data

  capacity  = { min = 0, max = 2 } # pauses when idle
  instances = 1
  protected = false # dev should be easy to throw away
}
