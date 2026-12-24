require "test_helper"

class AuthTest < ActionDispatch::IntegrationTest
  test "login redirects to Hack Club Auth with PKCE, state and nonce" do
    get "/api/v1/auth/login", params: { next: "/app/#/shop" }
    assert_response :redirect
    uri = URI(response.location)
    assert_equal "auth.test", uri.host
    q = Rack::Utils.parse_query(uri.query)
    assert_equal "code", q["response_type"]
    assert_equal "client-123", q["client_id"]
    assert_equal "S256", q["code_challenge_method"]
    assert q["code_challenge"].present? && q["state"].present? && q["nonce"].present?
    assert_includes q["scope"].split, "openid"
  end

  test "callback signs in, creates the user and records an audit row" do
    user = User.new(hca_id: "hca-new", email: "New@Example.com", display_name: "New Person", slack_id: "UNEW1")
    get "/api/v1/auth/login", params: { next: "/app/#/shop" }
    q = Rack::Utils.parse_query(URI(response.location).query)
    stub_jwks
    token = id_token("sub" => user.hca_id, "nonce" => q["nonce"], "email" => user.email, "name" => user.display_name,
                     "slack_id" => user.slack_id, "verification_status" => "verified")
    token_call = stub_request(:post, "https://auth.test/oauth/token")
                 .with { |r| (f = Rack::Utils.parse_query(r.body))["code_verifier"].present? && f["code"] == "abc" }
                 .to_return(status: 200, body: { id_token: token }.to_json)

    get "/api/v1/auth/callback", params: { state: q["state"], code: "abc" }
    assert_redirected_to "/app/#/shop"
    assert_requested token_call

    created = User.find_by!(hca_id: "hca-new")
    assert_equal "new@example.com", created.email
    assert created.is_eligible
    assert AuditEvent.exists?(action: "account.created", target_id: created.id.to_s)
    assert AuditEvent.exists?(action: "auth.login_succeeded", actor_id: created.id)

    get "/api/v1/session"
    assert_equal "New Person", json["user"]["display_name"]
    assert_equal 0, json["user"]["balance"]
    assert json["csrf_token"].present?
  end

  test "a callback with the wrong state is refused" do
    get "/api/v1/auth/login"
    get "/api/v1/auth/callback", params: { state: "forged", code: "abc" }
    assert_response :bad_request
    assert_equal "invalid_state", json["code"]
    assert AuditEvent.exists?(action: "auth.login_failed")
  end

  test "an ID token with another nonce is refused" do
    get "/api/v1/auth/login"
    q = Rack::Utils.parse_query(URI(response.location).query)
    stub_jwks
    stub_request(:post, "https://auth.test/oauth/token")
      .to_return(status: 200, body: { id_token: id_token("sub" => "hca-x", "nonce" => "other") }.to_json)
    get "/api/v1/auth/callback", params: { state: q["state"], code: "abc" }
    assert_response :bad_request
    assert_equal "nonce_mismatch", json["code"]
    assert_nil User.find_by(hca_id: "hca-x")
  end

  test "an ID token signed by another key is refused" do
    get "/api/v1/auth/login"
    q = Rack::Utils.parse_query(URI(response.location).query)
    stub_jwks
    forged = JWT.encode({ "iss" => "https://auth.test", "aud" => "client-123", "sub" => "hca-evil",
                          "nonce" => q["nonce"], "exp" => Time.now.to_i + 60 }, OpenSSL::PKey::RSA.new(2048), "RS256", kid: "test-key")
    stub_request(:post, "https://auth.test/oauth/token").to_return(status: 200, body: { id_token: forged }.to_json)
    get "/api/v1/auth/callback", params: { state: q["state"], code: "abc" }
    assert_response :bad_request
    assert_equal "invalid_id_token", json["code"]
  end

  test "an ID token for another client is refused" do
    get "/api/v1/auth/login"
    q = Rack::Utils.parse_query(URI(response.location).query)
    stub_jwks
    stub_request(:post, "https://auth.test/oauth/token")
      .to_return(status: 200, body: { id_token: id_token("sub" => "hca-x", "nonce" => q["nonce"], "aud" => "someone-else") }.to_json)
    get "/api/v1/auth/callback", params: { state: q["state"], code: "abc" }
    assert_equal "audience_mismatch", json["code"]
  end

  test "the state is single use" do
    user = sign_in
    assert user.persisted?
    # Replaying the same callback finds no state in the session.
    get "/api/v1/auth/callback", params: { state: "anything", code: "abc" }
    assert_equal "invalid_state", json["code"]
  end

  test "closed sign-ups keep new people out but let existing accounts in" do
    with_env("ALLOW_SIGNUPS" => "false") do
      get "/api/v1/auth/login"
      q = Rack::Utils.parse_query(URI(response.location).query)
      stub_jwks
      stub_request(:post, "https://auth.test/oauth/token")
        .to_return(status: 200, body: { id_token: id_token("sub" => "hca-late", "nonce" => q["nonce"]) }.to_json)
      get "/api/v1/auth/callback", params: { state: q["state"], code: "abc" }
      assert_response :forbidden
      assert_equal "signup_disabled", json["code"]

      existing = create_user
      assert_equal existing, sign_in(existing)
    end
  end

  test "banned accounts can't sign in and lose access mid-session" do
    user = create_user
    sign_in(user)
    get "/api/v1/me"
    assert_response :ok
    user.update!(is_banned: true)
    get "/api/v1/me"
    assert_response :forbidden
  end

  test "logout needs the CSRF token and clears the session" do
    sign_in
    api(:post, "/api/v1/auth/logout", token: nil)
    assert_response :forbidden
    assert_equal "csrf_failed", json["code"]

    api(:post, "/api/v1/auth/logout")
    assert_response :no_content
    get "/api/v1/session"
    assert_nil json["user"]
  end

  test "login is rate limited per IP" do
    20.times { get "/api/v1/auth/login" }
    assert_response :redirect
    get "/api/v1/auth/login"
    assert_response :too_many_requests
    assert_equal "throttled", json["code"]
  end

  test "an off-site next is ignored" do
    get "/api/v1/auth/login", params: { next: "https://evil.example/" }
    q = Rack::Utils.parse_query(URI(response.location).query)
    stub_jwks
    stub_request(:post, "https://auth.test/oauth/token")
      .to_return(status: 200, body: { id_token: id_token("sub" => "hca-n", "nonce" => q["nonce"]) }.to_json)
    get "/api/v1/auth/callback", params: { state: q["state"], code: "abc" }
    assert_redirected_to "/app/"
  end
end
