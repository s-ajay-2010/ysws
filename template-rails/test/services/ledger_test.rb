require "test_helper"

class LedgerTest < ActiveSupport::TestCase
  setup do
    @user = create_user
    @project = @user.projects.create!(name: "P", state: "approved")
  end

  test "a ship is credited once per project" do
    first = Ledger.credit_ship(user: @user, project: @project, seconds: 3600)
    second = Ledger.credit_ship(user: @user, project: @project, seconds: 99_999)
    assert_equal first, second
    assert_equal 10, Ledger.balance_for(@user)
  end

  test "the database refuses a second ship credit for a project" do
    Ledger.credit_ship(user: @user, project: @project, seconds: 3600)
    assert_raises(ActiveRecord::RecordNotUnique) do
      LedgerEntry.create!(user: @user, project: @project, kind: "ship", amount: 5, idempotency_key: "other")
    end
  end

  test "no approved time means no credit" do
    assert_nil Ledger.credit_ship(user: @user, project: @project, seconds: 0)
    assert_equal 0, LedgerEntry.count
  end

  test "ledger and audit rows are append-only" do
    entry = give(@user, 5)
    assert_raises(ActiveRecord::ReadOnlyRecord) { entry.update!(amount: 500) }
    assert_raises(ActiveRecord::ReadOnlyRecord, AppendOnly::ImmutableRecord) { entry.destroy! }
    assert_raises(AppendOnly::ImmutableRecord) { LedgerEntry.update_all(amount: 1) }
    event = AuditEvent.record!("test.event", actor: @user)
    assert_raises(ActiveRecord::ReadOnlyRecord) { event.update!(action: "rewritten") }
  end

  test "audit metadata can't carry secrets" do
    assert_raises(ArgumentError) { AuditEvent.record!("x", metadata: { access_token: "t" }) }
  end

  test "payout blocks run in order: multipliers, bonus, cap" do
    use_spec("multipliers" => { "first_ship" => { "enabled" => true, "multiplier" => 2 } },
             "payouts" => { "blocks" => [{ "type" => "first_ship" }, { "type" => "bonus", "amount" => 5, "label" => "Hi" },
                                         { "type" => "cap", "max" => 40 }] })
    payout = Payouts.ship(user: @user, project: @project, seconds: 3 * 3600)
    assert_equal 30, payout.base
    assert_equal 40, payout.amount # 30 x 2 = 60, + 5 = 65, capped at 40
    assert_equal %w[First\ ship Hi Payout\ cap], payout.parts.map { |p| p["name"] }
  end

  test "MAX_HOURS_PER_PROJECT caps the paid hours" do
    with_env("MAX_HOURS_PER_PROJECT" => "2") do
      payout = Payouts.ship(user: @user, project: @project, seconds: 10 * 3600)
      assert_equal 7200, payout.seconds
      assert_equal 20, payout.amount
    end
  end

  test "events from ysws.json multiply ships while they run" do
    use_spec("multipliers" => { "events" => true },
             "events" => [{ "name" => "Double week", "starts_at" => 1.day.ago.utc.iso8601,
                            "ends_at" => 1.day.from_now.utc.iso8601, "ship_multiplier" => 2 }])
    assert_equal 20, Payouts.ship(user: @user, project: @project, seconds: 3600).amount
  end
end
