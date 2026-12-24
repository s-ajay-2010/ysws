require "test_helper"

class WebhookTest < ActionDispatch::IntegrationTest
  setup do
    @user = create_user
    @project = @user.projects.create!(name: "Thing", state: "in_review", total_seconds: 3 * 3600)
    @review = Review.create!(project: @project, ari_id: "sub-1", status: "pending", submitted_at: Time.current)
  end

  def deliver(payload, delivery: SecureRandom.uuid, secret: "ari-webhook-secret", timestamp: Time.now.to_i)
    raw = payload.to_json
    sig = OpenSSL::HMAC.hexdigest("SHA256", secret, "#{timestamp}.#{delivery}.#{raw}")
    post "/api/v1/webhooks/ari", params: raw, headers: {
      "Content-Type" => "application/json", "X-Ari-Signature" => sig,
      "X-Ari-Timestamp" => timestamp.to_s, "X-Ari-Delivery-Id" => delivery
    }
  end

  def approval(minutes: 120, id: "sub-1")
    { event: "review.approved", external_id: @project.id.to_s, id: id, review: { approved_minutes: minutes } }
  end

  test "an approval moves the project and credits the ledger once" do
    deliver(approval)
    assert_response :ok
    assert json["handled"]
    assert_equal "approved", @project.reload.state
    assert_equal "approved", @review.reload.status
    entry = LedgerEntry.find_by!(project: @project, kind: "ship")
    assert_equal 20, entry.amount # 2 h x 10/h
    assert_equal 7200, entry.seconds
    assert AuditEvent.exists?(action: "review.decided", target_id: @project.id.to_s)
    assert AuditEvent.exists?(action: "ledger.credited", target_id: @project.id.to_s)
  end

  test "a redelivery of the same delivery id is a no-op" do
    delivery = SecureRandom.uuid
    deliver(approval, delivery: delivery)
    deliver(approval, delivery: delivery)
    assert json["duplicate"]
    assert_equal 1, LedgerEntry.where(project: @project).count
  end

  test "a second approval under a new delivery id doesn't pay twice" do
    deliver(approval)
    deliver(approval(minutes: 500))
    assert_response :ok
    assert_not json["handled"]
    assert_equal 1, LedgerEntry.where(project: @project).count
  end

  test "a decision must name the live submission id" do
    deliver(approval(id: "older-submission"))
    assert_not json["handled"]
    assert_equal "in_review", @project.reload.state
    assert_equal 0, LedgerEntry.count

    deliver(approval.except(:id))
    assert_not json["handled"]
  end

  test "approved time is capped at the time the project logged" do
    deliver(approval(minutes: 10_000))
    assert_equal 3 * 3600, LedgerEntry.find_by!(project: @project).seconds
  end

  test "changes and rejections move the project without paying" do
    deliver({ event: "review.changes", external_id: @project.id.to_s, id: "sub-1" })
    assert_equal "needs_checkpoint", @project.reload.state
    assert_equal 0, LedgerEntry.count
  end

  test "bad signatures, stale timestamps and unsigned bodies are refused" do
    deliver(approval, secret: "wrong")
    assert_response :unauthorized
    deliver(approval, timestamp: Time.now.to_i - 3600)
    assert_response :unauthorized
    post "/api/v1/webhooks/ari", params: approval.to_json, headers: { "Content-Type" => "application/json" }
    assert_response :unauthorized
    assert_equal "in_review", @project.reload.state
  end

  test "a signed body missing event or external_id is refused" do
    deliver({ event: "review.approved" })
    assert_response :unprocessable_content
  end

  test "an unknown project is acknowledged but not handled" do
    deliver({ event: "review.approved", external_id: "999999", id: "x" })
    assert_response :ok
    assert_not json["handled"]
  end

  test "without a webhook secret the endpoint is off" do
    with_env("ARI_WEBHOOK_SECRET" => "") do
      deliver(approval)
      assert_response :service_unavailable
    end
  end
end
