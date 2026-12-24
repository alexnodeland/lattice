# The images stackr runs as they are, pinned as compose.yaml pins them, which scripts/check-config
# holds them to; each service's size; and where each service is, by its name in the namespace.

data "aws_region" "current" {}

locals {
  upstream = {
    gotrue           = "supabase/gotrue:v2.200.0@sha256:d802683e59043f37d2e08be01cdbdc496f0003d971b0baff6963060180cc601e"
    langfuse_web     = "langfuse/langfuse:4.101.0@sha256:4992628a2ba61e49224819c66a7de2aac7a0c7255ee51e1023ee492480ca0a47"
    langfuse_worker  = "langfuse/langfuse-worker:4.101.0@sha256:870d9eda1a14f7667a13c2078a966a5968e932ac156f23651737d488a7729a85"
    curl             = "curlimages/curl:8.22.0@sha256:58adaa4e8dca9c988bae2aba4ab3434a0bb2da16bbe3f92dec39ec7785166777"
    clickhouse       = "clickhouse/clickhouse-server:26.12.5.12-ubuntu@sha256:9fefcc273504e6d1837fcd9e5ca9a9ad37cda9cbfa533f9a0c9b6f21667acccc"
    prometheus       = "prom/prometheus:v3.15.0@sha256:efd719c99d83b060d9daefdcf00360461adf279f45ef5391f8d111892118753e"
    prom_label_proxy = "quay.io/prometheuscommunity/prom-label-proxy:v0.15.1@sha256:186f9fe791158ef25d6f810109746ac0acdb35cb8401b554526c77c065483373"
  }

  sizes = merge({
    app              = { cpu = 512, memory = 1024 }
    gotrue           = { cpu = 256, memory = 512 }
    litellm          = { cpu = 1024, memory = 2048 }
    langfuse-web     = { cpu = 1024, memory = 2048 }
    langfuse-worker  = { cpu = 1024, memory = 2048 }
    otel-collector   = { cpu = 512, memory = 1024 }
    tempo            = { cpu = 512, memory = 1024 }
    loki             = { cpu = 512, memory = 1024 }
    pyroscope        = { cpu = 512, memory = 1024 }
    grafana          = { cpu = 256, memory = 512 }
    clickhouse       = { cpu = 1024, memory = 4096 }
    prometheus       = { cpu = 512, memory = 1024 }
    prom-label-proxy = { cpu = 256, memory = 512 }
    db-init          = { cpu = 256, memory = 512 }
    auth-keys        = { cpu = 256, memory = 512 }
    db-roles         = { cpu = 256, memory = 512 }
  }, var.sizes)

  region    = data.aws_region.current.region
  namespace = "stackr.internal"
  grantr    = var.application.access == "grantr"

  # What every task shares: the cluster and the private subnets.
  task = {
    deployment   = var.name
    cluster_arn  = aws_ecs_cluster.this.arn
    subnet_ids   = module.network.private_subnet_ids
    namespace_id = aws_service_discovery_private_dns_namespace.this.id
  }

  # The secrets that rotate, by the services that read them: each service's `after` carries their
  # versions, so a rotated one deploys it again.
  reads = {
    grafana         = ["database-grafana"]
    langfuse-web    = ["database-langfuse", "valkey", "langfuse-nextauth-secret"]
    langfuse-worker = ["database-langfuse", "valkey"]
    litellm         = ["database-litellm", "valkey", "litellm-master-key"]
    gotrue          = ["database-gotrue", "gotrue-jwt-secret"]
    app             = ["database-app-owner", "database-app"]
  }
  versions_of = { for service, keys in local.reads : service => {
    for key in keys : "version/${key}" => tostring(lookup(var.secret_versions, key, 1))
  } }

  # The application's database: its owner, which migrates, and with grantr the role it works as.
  app_database = replace(var.application.name, "-", "_")
  # The application's schema: its DATABASE_SCHEMA, or the template's default, its package's name.
  app_schema = lookup(var.application.environment, "DATABASE_SCHEMA", local.app_database)
  hosts = {
    app  = "app.${var.domain}"
    auth = "auth.${var.domain}"
  }
  postgres_tls = var.tls_to_data ? "require" : "prefer"
}
