ENV["RAILS_ENV"] ||= "test"
require_relative "../config/environment"
require "rails/test_help"
require "webmock/minitest"

WebMock.disable_net_connect!

module TestEnv
  # Provider endpoints are pinned, so no discovery call is needed.
  BASE = {
    "HACKCLUB_ISSUER" => "https://auth.test",
    "HACKCLUB_CLIENT_ID" => "client-123",
    "HACKCLUB_CLIENT_SECRET" => "client-secret",
    "HACKCLUB_REDIRECT_URI" => "http://www.example.com/api/v1/auth/callback",
    "HACKCLUB_AUTHORIZATION_ENDPOINT" => "https://auth.test/oauth/authorize",
    "HACKCLUB_TOKEN_ENDPOINT" => "https://auth.test/oauth/token",
    "HACKCLUB_JWKS_URI" => "https://auth.test/oauth/jwks",
    "HACKATIME_API_BASE" => "https://hackatime.test",
    "HACKATIME_CLIENT_ID" => "ht-client",
    "HACKATIME_REDIRECT_URI" => "http://www.example.com/api/v1/hackatime/callback",
    "ARI_API_BASE" => "https://ari.test",
    "ARI_PROGRAM_ID" => "prog-1",
    "ARI_SIGNING_SECRET" => "ari-signing-secret",
    "ARI_WEBHOOK_SECRET" => "ari-webhook-secret",
    "CURRENCY_PER_HOUR" => "10",
    "CACHET_BASE_URL" => ""
  }.freeze

  RSA_KEY = OpenSSL::PKey::RSA.new(2048)
  JWK = JWT::JWK.new(RSA_KEY, kid: "test-key")
end

class ActiveSupport::TestCase
  parallelize(workers: 1)

  setup do
    @saved_env = ENV.to_h
    TestEnv::BASE.each { |k, v| ENV[k] = v }
    Ysws.spec = Ysws.default_spec
    Rails.cache.clear
  end

  teardown do
    ENV.replace(@saved_env)
    Ysws.spec = Ysws.default_spec
    WebMock.reset!
  end

  def with_env(values)
    old = values.keys.to_h { |k| [k, ENV[k]] }
    values.each { |k, v| ENV[k] = v }
    yield
  ensure
    old.each { |k, v| v.nil? ? ENV.delete(k) : ENV[k] = v }
  end

  def use_spec(data) = (Ysws.spec = Ysws.parse_spec(data))

  def create_user(**attrs)
    n = SecureRandom.hex(4)
    User.create!({ hca_id: "hca-#{n}", email: "u#{n}@example.com", display_name: "User #{n}",
                   slack_id: "U#{n.upcase}" }.merge(attrs))
  end

  def give(user, amount)
    LedgerEntry.create!(user: user, kind: "adjustment", amount: amount, reason: "test",
                        idempotency_key: "test:#{SecureRandom.hex(8)}")
  end

  def id_token(claims)
    now = Time.now.to_i
    payload = { "iss" => "https://auth.test", "aud" => "client-123", "iat" => now, "exp" => now + 300 }.merge(claims)
    JWT.encode(payload, TestEnv::RSA_KEY, "RS256", kid: "test-key")
  end

  def stub_jwks
    stub_request(:get, "https://auth.test/oauth/jwks")
      .to_return(status: 200, body: { keys: [TestEnv::JWK.export] }.to_json, headers: { "Content-Type" => "application/json" })
  end
end

class ActionDispatch::IntegrationTest
  def json = JSON.parse(response.body)

  def csrf_token
    get "/api/v1/session"
    json["csrf_token"]
  end

  def api(method, path, body: nil, token: :fetch, headers: {})
    token = csrf_token if token == :fetch
    headers = headers.merge("X-CSRFToken" => token) if token
    opts = { headers: headers.merge("Accept" => "application/json") }
    opts[:params] = body.to_json if body
    opts[:headers]["Content-Type"] = "application/json" if body
    send(method, path, **opts)
  end

  # Runs the real sign-in: /auth/login, then the callback with a signed ID token.
  def sign_in(user = nil, claims: {})
    user ||= create_user
    get "/api/v1/auth/login"
    assert_response :redirect
    query = Rack::Utils.parse_query(URI(response.location).query)
    stub_jwks
    token = id_token({ "sub" => user.hca_id, "nonce" => query["nonce"], "email" => user.email,
                       "name" => user.display_name, "slack_id" => user.slack_id }.merge(claims))
    stub_request(:post, "https://auth.test/oauth/token")
      .to_return(status: 200, body: { id_token: token, access_token: "x" }.to_json, headers: { "Content-Type" => "application/json" })
    get "/api/v1/auth/callback", params: { state: query["state"], code: "the-code" }
    assert_response :redirect
    User.find_by!(hca_id: user.hca_id)
  end
end
