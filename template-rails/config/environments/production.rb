require "active_support/core_ext/integer/time"
require "active_support/core_ext/numeric/bytes"

Rails.application.configure do
  config.enable_reloading = false
  config.eager_load = true
  config.consider_all_requests_local = false

  # Behind the platform's TLS proxy. Set FORCE_SSL=false only for a plain
  # HTTP test box; session cookies are Secure either way.
  config.assume_ssl = ENV.fetch("FORCE_SSL", "true") == "true"
  config.force_ssl = ENV.fetch("FORCE_SSL", "true") == "true"
  config.ssl_options = { redirect: { exclude: ->(request) { request.path == "/healthz" } } }

  config.log_tags = [:request_id]
  config.logger = ActiveSupport::TaggedLogging.logger(STDOUT)
  config.log_level = ENV.fetch("LOG_LEVEL", "info").downcase
  config.silence_healthcheck_path = "/healthz"
  config.active_support.report_deprecations = false

  # Rate limits and OIDC discovery are cached here. memory_store is per
  # process; run one Puma worker (threads are fine) or swap in a shared store.
  config.cache_store = :memory_store, { size: 64.megabytes }

  config.i18n.fallbacks = true
  config.active_record.dump_schema_after_migration = false
  config.active_record.attributes_for_inspect = [:id]

  # Host header allow-list (comma separated). Blank allows any host.
  hosts = ENV.fetch("ALLOWED_HOSTS", "").split(",").map(&:strip).reject(&:empty?)
  config.hosts.concat(hosts) if hosts.any?
  config.host_authorization = { exclude: ->(request) { request.path == "/healthz" } }
end
