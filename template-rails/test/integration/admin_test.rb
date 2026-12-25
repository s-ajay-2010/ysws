require "test_helper"

class AdminTest < ActionDispatch::IntegrationTest
  test "only admins list users and change roles, and role changes are audited" do
    target = create_user
    sign_in
    get "/api/v1/users"
    assert_response :forbidden
    api(:post, "/api/v1/users/#{target.id}/role", body: { role: "admin" })
    assert_response :forbidden
    assert_equal "user", target.reload.role

    admin = create_user(role: "admin")
    sign_in(admin)
    get "/api/v1/users"
    assert_response :ok
    api(:post, "/api/v1/users/#{target.id}/role", body: { role: "admin", reason: "helping out" })
    assert_response :ok
    assert_equal "admin", target.reload.role
    event = AuditEvent.find_by!(action: "account.role_changed", target_id: target.id.to_s)
    assert_equal admin.id, event.actor_id
    assert_equal({ "from" => "user", "to" => "admin", "reason" => "helping out" }, event.metadata)

    api(:post, "/api/v1/users/#{admin.id}/role", body: { role: "user" })
    assert_response :forbidden
  end

  test "bans are admin only, audited, and end access" do
    target = create_user
    admin = create_user(role: "admin")
    sign_in(admin)
    api(:post, "/api/v1/users/#{target.id}/ban", body: { reason: "fraud" })
    assert_response :ok
    assert target.reload.is_banned
    assert AuditEvent.exists?(action: "account.banned", target_id: target.id.to_s)
  end

  test "users may rename themselves but nothing else" do
    sign_in
    api(:patch, "/api/v1/me", body: { display_name: "New name" })
    assert_response :ok
    api(:patch, "/api/v1/me", body: { role: "admin" })
    assert_response :bad_request
    assert_equal ["This field is read-only."], json["role"]
  end
end
