# Ledger writers and the balance reader. Every write names an idempotency
# key, so a replayed request is a no-op instead of a second movement.
# Spending locks the user row first (see Shop.create_order).
module Ledger
  module_function

  def balance_for(user) = LedgerEntry.where(user_id: user.id).sum(:amount).to_i

  def create(user:, kind:, amount:, reason:, idempotency_key:, seconds: 0, project: nil)
    LedgerEntry.find_by(idempotency_key: idempotency_key) ||
      LedgerEntry.create!(user: user, project: project, kind: kind, amount: amount, seconds: seconds,
                          reason: reason[0, 200], idempotency_key: idempotency_key)
  end

  # Pays an approved project once: the (project, kind) unique index means a
  # second approval returns the first row instead of paying twice. No time
  # approved means no credit.
  def credit_ship(user:, project:, seconds:, quality: nil, at: Time.current, request: nil)
    return nil if seconds <= 0

    existing = LedgerEntry.find_by(project_id: project.id, kind: "ship")
    return existing if existing

    payout = Payouts.ship(user: user, project: project, seconds: seconds, quality: quality, at: at)
    return nil if payout.amount <= 0

    entry = LedgerEntry.create!(
      user: user, project: project, kind: "ship", seconds: payout.seconds, amount: payout.amount,
      multiplier: payout.multiplier, details: payout.details, reason: "Approved ship: #{project.name}"[0, 200],
      idempotency_key: "ship:#{project.id}"
    )
    AuditEvent.record!(AuditEvent::LEDGER_CREDITED, target: project, request: request,
                                                   metadata: { amount: entry.amount, seconds: entry.seconds, user: user.id, kind: "ship" })
    entry
  end

  def charge(user:, amount:, reason:, idempotency_key:)
    raise ArgumentError, "a charge must move a positive amount" unless amount.positive?

    create(user: user, kind: "purchase", amount: -amount, reason: reason, idempotency_key: idempotency_key)
  end

  def refund(user:, amount:, reason:, idempotency_key:)
    raise ArgumentError, "a refund must move a positive amount" unless amount.positive?

    create(user: user, kind: "refund", amount: amount, reason: reason, idempotency_key: idempotency_key)
  end
end
