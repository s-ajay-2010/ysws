Rails.application.configure do
  config.enable_reloading = false
  config.eager_load = ENV["CI"].present?
  config.consider_all_requests_local = true
  # A real store, so the rate-limit tests can count requests.
  config.cache_store = :memory_store
  config.action_dispatch.show_exceptions = :rescuable
  # CSRF is on in tests: the suite proves session writes need the token.
  config.action_controller.allow_forgery_protection = true
  config.active_support.deprecation = :stderr
  config.action_controller.raise_on_missing_callback_actions = true
end
