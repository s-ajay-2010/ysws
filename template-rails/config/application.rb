require_relative "boot"

require "rails"
require "active_model/railtie"
require "active_job/railtie"
require "active_record/railtie"
require "action_controller/railtie"
require "action_view/railtie"
require "rails/test_unit/railtie"

Bundler.require(*Rails.groups)

# ysws.json is read before anything else: its "env" block seeds environment
# defaults (a real environment variable always wins), so every setting below
# already sees them.
require_relative "../lib/ysws/spec"
require_relative "../lib/ysws/conf"
Ysws.load_spec!(File.expand_path("..", __dir__))

module YswsBackend
  class Application < Rails::Application
    config.load_defaults 8.1
    config.autoload_lib(ignore: %w[assets tasks ysws])

    config.time_zone = "UTC"
    config.api_only = true

    # The API is used by a browser on the same site, signed in with a session
    # cookie, so the cookie and session middleware an API-only app drops are
    # put back. The session is an encrypted, HttpOnly cookie.
    config.middleware.use ActionDispatch::Cookies
    config.middleware.use ActionDispatch::Session::CookieStore,
      key: "_ysws_session",
      httponly: true,
      same_site: :lax,
      secure: Rails.env.production?,
      expire_after: 14.days

    # Tokens at rest (Hackatime access tokens) use Active Record Encryption.
    # FIELD_ENCRYPTION_KEYS: comma separated; the first key encrypts and every
    # key decrypts, the same rotation rule as the Django backend.
    keys = ENV.fetch("FIELD_ENCRYPTION_KEYS", "").split(",").map(&:strip).reject(&:empty?)
    if keys.empty? && !Rails.env.production?
      keys = ["dev-only-field-encryption-key-not-for-production"]
    end
    if keys.any?
      # Active Record encrypts with the *last* primary key, so reverse the list.
      config.active_record.encryption.primary_key = keys.reverse
      config.active_record.encryption.key_derivation_salt =
        ENV.fetch("FIELD_ENCRYPTION_SALT", "ysws-field-encryption")
      config.active_record.encryption.support_unencrypted_data = false
    end

    config.filter_parameters += %i[code state access_token id_token code_verifier]
  end
end
