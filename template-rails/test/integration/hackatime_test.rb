require "test_helper"

class HackatimeTest < ActionDispatch::IntegrationTest
  setup { @user = sign_in }

  def connect_and_callback(profile_id: "77", token: "ht-secret-token")
    get "/api/v1/hackatime/connect", params: { next: "/app/" }
    assert_response :redirect
    q = Rack::Utils.parse_query(URI(response.location).query)
    assert_equal "S256", q["code_challenge_method"]
    stub_request(:post, "https://hackatime.test/oauth/token")
      .with { |r| Rack::Utils.parse_query(r.body)["code_verifier"].present? }
      .to_return(status: 200, body: { access_token: token, scope: "profile read" }.to_json)
    stub_request(:get, "https://hackatime.test/api/v1/authenticated/me")
      .to_return(status: 200, body: { id: profile_id, github_username: "gh" }.to_json)
    get "/api/v1/hackatime/callback", params: { code: "c", state: q["state"] }
  end

  test "linking stores the token encrypted and tells the session" do
    connect_and_callback
    assert_redirected_to "/app/"
    account = HackatimeAccount.find_by!(user: @user)
    assert_equal "ht-secret-token", account.access_token
    raw = HackatimeAccount.connection.select_value("SELECT access_token FROM hackatime_accounts WHERE id = #{account.id}")
    assert_not_includes raw, "ht-secret-token"
    assert AuditEvent.exists?(action: "hackatime.connected", actor_id: @user.id)

    get "/api/v1/session"
    assert json["user"]["hackatime_connected"]
    assert_equal "Hackatime is connected.", json["messages"].first["text"]
  end

  test "one Hackatime identity backs one account" do
    other = create_user
    HackatimeAccount.create!(user: other, hackatime_user_id: "77", access_token: "theirs")
    connect_and_callback(profile_id: "77")
    assert_redirected_to "/app/"
    assert_nil HackatimeAccount.find_by(user: @user)&.access_token.presence
    get "/api/v1/session"
    assert_match(/already connected to another account/, json["messages"].first["text"])
  end

  test "disconnecting keeps the identity claimed" do
    connect_and_callback(profile_id: "77")
    api(:post, "/api/v1/hackatime/disconnect")
    assert_response :no_content
    assert_equal "77", HackatimeAccount.find_by!(user: @user).hackatime_user_id

    intruder = create_user
    sign_in(intruder)
    connect_and_callback(profile_id: "77", token: "intruder-token")
    assert_nil HackatimeAccount.find_by(user: intruder)
  end

  test "a callback with a forged state is refused" do
    get "/api/v1/hackatime/connect"
    get "/api/v1/hackatime/callback", params: { code: "c", state: "forged" }
    assert_response :bad_request
    assert_equal "state_mismatch", json["code"]
  end
end
