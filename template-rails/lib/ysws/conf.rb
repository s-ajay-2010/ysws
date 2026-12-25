# frozen_string_literal: true

require "date"

module Ysws
  # The program's settings, read from the environment on every call so tests
  # (and a restart after editing ysws.json) see the current values. ysws.json's
  # "env" block has already been merged in as defaults by Ysws.load_spec!.
  #
  # Variable names and defaults match template/.env.example.
  module Conf
    module_function

    def str(name, default = "")
      value = ENV[name]
      value.nil? || value.strip.empty? ? default : value.strip
    end

    def int(name, default = 0)
      Integer(str(name, default.to_s), 10)
    rescue ArgumentError, TypeError
      default
    end

    def float(name, default = 0.0)
      Float(str(name, default.to_s))
    rescue ArgumentError, TypeError
      default
    end

    def bool(name, default = false)
      value = str(name, "")
      return default if value.empty?

      %w[1 true yes on].include?(value.downcase)
    end

    def list(name, default = [])
      value = ENV[name]
      return default if value.nil?

      value.split(",").map(&:strip).reject(&:empty?)
    end

    # -- program identity -----------------------------------------------------
    def program_name = str("PROGRAM_NAME", "YSWS")

    def program_slug
      slug = str("PROGRAM_SLUG")
      slug = program_name.downcase.gsub(/[^a-z0-9]+/, "-").gsub(/\A-+|-+\z/, "") if slug.empty?
      slug[0, 63].presence || "ysws"
    end

    def program
      {
        name: program_name,
        slug: program_slug,
        tagline: str("PROGRAM_TAGLINE", "You Ship, We Ship."),
        currency_name: str("CURRENCY_NAME", "Tokens"),
        currency_symbol: str("CURRENCY_SYMBOL", "TK"),
        track: str("PROGRAM_TRACK", "software"),
        contact_email: str("PROGRAM_CONTACT_EMAIL"),
        slack_channel: str("PROGRAM_SLACK_CHANNEL")
      }
    end

    # -- currency and ship rules ---------------------------------------------
    def currency_per_hour = [int("CURRENCY_PER_HOUR", 5), 1].max

    def max_hours_per_project
      value = int("MAX_HOURS_PER_PROJECT", 0)
      value.positive? ? value : nil
    end

    def lang_required = list("LANG_REQUIRED")
    def lang_min_ratio = float("LANG_MIN_RATIO", 0.0)
    def lang_capped = list("LANG_CAPPED")
    def lang_capped_max_ratio = float("LANG_CAPPED_MAX_RATIO", 1.0)

    def source_extensions
      list("SOURCE_EXTENSIONS").map { |e| e.start_with?(".") ? e.downcase : ".#{e.downcase}" }
    end

    def min_source_files = int("MIN_SOURCE_FILES", 0)
    def min_ship_hours = float("MIN_SHIP_HOURS", 0.0)

    def ignore_langs
      list("IGNORE_LANGS", %w[Dockerfile Shell Makefile Batchfile Markdown Text JSON YAML])
    end

    def require_verification? = bool("REQUIRE_VERIFICATION", false)
    def allow_signups? = bool("ALLOW_SIGNUPS", true)
    def shop_enabled? = bool("ENABLE_SHOP", Ysws.spec.modules.shop)

    def hackatime_start_date
      value = str("HACKATIME_START_DATE")
      value.empty? ? nil : Date.iso8601(value)
    rescue Date::Error
      nil
    end

    # -- sign-in ----------------------------------------------------------------
    def post_login_redirect = str("AUTH_POST_LOGIN_REDIRECT", "/app/")
    def auth_state_ttl = int("AUTH_STATE_TTL_SECONDS", 600)
    def hackclub_issuer = str("HACKCLUB_ISSUER", "https://auth.hackclub.com").chomp("/")
    def hackclub_client_id = str("HACKCLUB_CLIENT_ID")
    def hackclub_client_secret = str("HACKCLUB_CLIENT_SECRET")
    def hackclub_redirect_uri = str("HACKCLUB_REDIRECT_URI", "http://localhost:3000/api/v1/auth/callback")

    def hackclub_scopes
      list("HACKCLUB_SCOPES", %w[openid profile email name slack_id verification_status address])
    end

    def hackclub_timeout = float("HACKCLUB_TIMEOUT_SECONDS", 8.0)
    def hackclub_discovery_ttl = int("HACKCLUB_DISCOVERY_TTL_SECONDS", 3600)
    def hackclub_jwks_ttl = int("HACKCLUB_JWKS_TTL_SECONDS", 300)
    def hackclub_clock_skew = int("HACKCLUB_CLOCK_SKEW_SECONDS", 60)
    def hackclub_token_auth_method = str("HACKCLUB_TOKEN_AUTH_METHOD", "client_secret_post")
    def hackclub_eligible_statuses = list("HACKCLUB_ELIGIBLE_STATUSES", ["verified"]).map(&:downcase)
    def hackclub_authorization_endpoint = str("HACKCLUB_AUTHORIZATION_ENDPOINT")
    def hackclub_token_endpoint = str("HACKCLUB_TOKEN_ENDPOINT")
    def hackclub_jwks_uri = str("HACKCLUB_JWKS_URI")

    # -- Hackatime ----------------------------------------------------------------
    def hackatime_api_base = str("HACKATIME_API_BASE", "https://hackatime.hackclub.com").chomp("/")
    def hackatime_client_id = str("HACKATIME_CLIENT_ID")
    def hackatime_client_secret = str("HACKATIME_CLIENT_SECRET")
    def hackatime_redirect_uri = str("HACKATIME_REDIRECT_URI", "http://localhost:3000/api/v1/hackatime/callback")
    def hackatime_timeout = float("HACKATIME_TIMEOUT_SECONDS", 8.0)

    # -- Ari ------------------------------------------------------------------------
    def ari_api_base = str("ARI_API_BASE", "https://webhooks.ari.hackclub.com").chomp("/")
    def ari_program_id = str("ARI_PROGRAM_ID")
    def ari_signing_secret = str("ARI_SIGNING_SECRET")
    def ari_webhook_secret = str("ARI_WEBHOOK_SECRET")
    def ari_timeout = float("ARI_TIMEOUT_SECONDS", 15.0)
    def ari_webhook_tolerance = int("ARI_WEBHOOK_TOLERANCE_SECONDS", 300)

    # -- misc ---------------------------------------------------------------------------
    def github_token = str("GITHUB_TOKEN")
    def cachet_base_url = str("CACHET_BASE_URL", "https://cachet.dunkirk.sh").chomp("/")
  end
end
