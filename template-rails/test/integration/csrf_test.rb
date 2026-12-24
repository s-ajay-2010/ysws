require "test_helper"

class CsrfTest < ActionDispatch::IntegrationTest
  setup { sign_in }

  test "a session write without the token is refused" do
    api(:post, "/api/v1/projects/", body: { name: "No token" }, token: nil)
    assert_response :forbidden
    assert_equal "csrf_failed", json["code"]
    assert_equal 0, Project.count
  end

  test "a forged token is refused" do
    api(:post, "/api/v1/projects/", body: { name: "Forged" }, token: "not-the-token")
    assert_response :forbidden
  end

  test "the token from /session works in X-CSRFToken (Django style) and X-CSRF-Token" do
    api(:post, "/api/v1/projects/", body: { name: "Django header" })
    assert_response :created

    token = csrf_token
    post "/api/v1/projects", params: { name: "Rails header" }.to_json,
                             headers: { "X-CSRF-Token" => token, "Content-Type" => "application/json" }
    assert_response :created
    assert_equal 2, Project.count
  end

  test "GETs need no token" do
    get "/api/v1/projects/"
    assert_response :ok
  end
end
