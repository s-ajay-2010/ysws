# Hack Club Auth (OIDC) for sign-in: discovery, PKCE, the token exchange and
# ID token verification. Mirrors template/apps/accounts/oauth.py.
module HackClubAuth
  class Error < StandardError
    attr_reader :code

    def initialize(code, message)
      super(message)
      @code = code
    end
  end

  Provider = Data.define(:authorization_endpoint, :token_endpoint, :jwks_uri)

  ALGORITHMS = %w[RS256 PS256 ES256].freeze
  LOOPBACK = %w[localhost 127.0.0.1 ::1].freeze
  DISCOVERY_CACHE_KEY = "oidc:hackclub:discovery".freeze

  module_function

  def conf = Ysws::Conf

  # -- PKCE and single-use values ---------------------------------------------
  def pkce_pair
    verifier = SecureRandom.urlsafe_base64(64)
    challenge = Base64.urlsafe_encode64(Digest::SHA256.digest(verifier), padding: false)
    [verifier, challenge]
  end

  def random_token = SecureRandom.urlsafe_base64(32)

  # -- provider --------------------------------------------------------------
  def require_https!(url, what)
    uri = URI(url.to_s)
    return url if uri.scheme == "https" && uri.host.present?
    return url if !Rails.env.production? && uri.scheme == "http" && LOOPBACK.include?(uri.host)

    raise Error.new("provider_misconfigured", "#{what} must be an absolute https URL.")
  rescue URI::InvalidURIError
    raise Error.new("provider_misconfigured", "#{what} must be an absolute https URL.")
  end

  def provider(refresh: false)
    pinned = [conf.hackclub_authorization_endpoint, conf.hackclub_token_endpoint, conf.hackclub_jwks_uri]
    if pinned.any?(&:present?)
      unless pinned.all?(&:present?)
        raise Error.new("provider_misconfigured",
                        "HACKCLUB_AUTHORIZATION_ENDPOINT, HACKCLUB_TOKEN_ENDPOINT and " \
                        "HACKCLUB_JWKS_URI must be set together.")
      end
      return Provider.new(
        authorization_endpoint: require_https!(pinned[0], "authorization endpoint"),
        token_endpoint: require_https!(pinned[1], "token endpoint"),
        jwks_uri: require_https!(pinned[2], "JWKS URI")
      )
    end

    Rails.cache.delete(DISCOVERY_CACHE_KEY) if refresh
    doc = Rails.cache.fetch(DISCOVERY_CACHE_KEY, expires_in: conf.hackclub_discovery_ttl) do
      url = require_https!("#{conf.hackclub_issuer}/.well-known/openid-configuration", "issuer")
      res = HttpJson.get(url, timeout: conf.hackclub_timeout)
      raise Error.new("provider_unavailable", "Hack Club Auth is unreachable.") unless res.status == 200 && res.body.is_a?(Hash)

      res.body.slice("authorization_endpoint", "token_endpoint", "jwks_uri")
    end
    Provider.new(
      authorization_endpoint: require_https!(doc["authorization_endpoint"], "authorization endpoint"),
      token_endpoint: require_https!(doc["token_endpoint"], "token endpoint"),
      jwks_uri: require_https!(doc["jwks_uri"], "JWKS URI")
    )
  rescue HttpJson::Error
    raise Error.new("provider_unavailable", "Hack Club Auth is unreachable.")
  end

  def authorization_url(state:, nonce:, code_challenge:)
    uri = URI(provider.authorization_endpoint)
    query = URI.decode_www_form(uri.query.to_s).to_h.merge(
      "response_type" => "code",
      "client_id" => conf.hackclub_client_id,
      "redirect_uri" => conf.hackclub_redirect_uri,
      "scope" => conf.hackclub_scopes.join(" "),
      "state" => state,
      "nonce" => nonce,
      "code_challenge" => code_challenge,
      "code_challenge_method" => "S256"
    )
    uri.query = URI.encode_www_form(query)
    uri.to_s
  end

  # -- token exchange ------------------------------------------------------------
  def exchange_code(code:, code_verifier:)
    form = {
      "grant_type" => "authorization_code", "code" => code,
      "redirect_uri" => conf.hackclub_redirect_uri, "code_verifier" => code_verifier
    }
    basic = nil
    if conf.hackclub_token_auth_method == "client_secret_basic"
      basic = [conf.hackclub_client_id, conf.hackclub_client_secret]
    else
      form["client_id"] = conf.hackclub_client_id
      form["client_secret"] = conf.hackclub_client_secret
    end
    res = HttpJson.post_form(provider.token_endpoint, form, basic_auth: basic, timeout: conf.hackclub_timeout)
    # The body is never logged: it can echo the code or the client secret.
    raise Error.new("token_exchange_failed", "Hack Club Auth rejected the sign-in.") if res.status >= 400
    unless res.body.is_a?(Hash) && res.body["id_token"].present?
      raise Error.new("token_exchange_failed", "Hack Club Auth returned no identity token.")
    end

    res.body
  rescue HttpJson::Error
    raise Error.new("provider_unavailable", "Hack Club Auth is unreachable.")
  end

  # -- ID token verification -----------------------------------------------------------
  def jwks(refresh: false)
    key = "oidc:hackclub:jwks:#{provider.jwks_uri}"
    Rails.cache.delete(key) if refresh
    doc = Rails.cache.fetch(key, expires_in: conf.hackclub_jwks_ttl) do
      res = HttpJson.get(provider.jwks_uri, timeout: conf.hackclub_timeout)
      unless res.status == 200 && res.body.is_a?(Hash) && res.body["keys"].present?
        raise Error.new("provider_unavailable", "Could not load Hack Club Auth signing keys.")
      end

      res.body
    end
    JWT::JWK::Set.new(doc)
  rescue HttpJson::Error
    raise Error.new("provider_unavailable", "Could not load Hack Club Auth signing keys.")
  end

  def decode(id_token)
    [false, true].each do |refresh| # one retry covers a key rotation
      keys = jwks(refresh: refresh)
      begin
        # Claims are checked by validate_claims (with our own clock skew).
        payload, = JWT.decode(id_token, nil, true, algorithms: ALGORITHMS, jwks: keys,
                                                   verify_expiration: false, verify_iat: false)
        return payload
      rescue JWT::ExpiredSignature
        raise Error.new("token_expired", "The sign-in token has expired.")
      rescue JWT::DecodeError
        next
      end
    end
    raise Error.new("invalid_id_token", "The identity token could not be verified.")
  end

  def validate_claims(claims, nonce:)
    if claims["iss"].to_s.chomp("/") != conf.hackclub_issuer || conf.hackclub_issuer.empty?
      raise Error.new("issuer_mismatch", "The identity token came from an unexpected issuer.")
    end

    client_id = conf.hackclub_client_id
    audiences = Array(claims["aud"]).map(&:to_s)
    azp = claims["azp"]
    if client_id.empty? || !audiences.include?(client_id) || (!azp.nil? && azp.to_s != client_id)
      raise Error.new("audience_mismatch", "The identity token was not issued for this app.")
    end

    token_nonce = claims["nonce"].to_s
    unless nonce.present? && token_nonce.present? && ActiveSupport::SecurityUtils.secure_compare(token_nonce, nonce)
      raise Error.new("nonce_mismatch", "The sign-in response did not match this browser session.")
    end

    now = Time.now.to_i
    skew = conf.hackclub_clock_skew
    exp = Integer(claims["exp"], exception: false)
    iat = claims.key?("iat") ? Integer(claims["iat"], exception: false) : nil
    raise Error.new("invalid_id_token", "The identity token is missing timestamps.") if exp.nil? || (claims.key?("iat") && iat.nil?)
    raise Error.new("token_expired", "The sign-in token has expired.") if exp + skew < now
    raise Error.new("invalid_id_token", "The identity token is not valid yet.") if iat && iat - skew > now

    sub = claims["sub"]
    unless sub.is_a?(String) && sub.strip.present? && sub.length <= 191
      raise Error.new("missing_subject", "The identity token has no usable subject.")
    end

    claims
  end

  # The back-channel half of the flow: exchange the code, verify the ID token.
  def authenticate_code(code:, code_verifier:, nonce:)
    tokens = exchange_code(code: code, code_verifier: code_verifier)
    validate_claims(decode(tokens["id_token"]), nonce: nonce)
  end
end
