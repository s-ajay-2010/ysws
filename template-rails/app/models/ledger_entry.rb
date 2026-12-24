# One movement in a user's currency balance. `amount` is signed: credits
# (approved ships, refunds) are positive and charges (orders) negative. A
# balance is always the sum of the column; there is no stored balance.
class LedgerEntry < ApplicationRecord
  include AppendOnly

  KINDS = %w[ship purchase refund adjustment review_pay].freeze
  belongs_to :user
  belongs_to :project, optional: true
  validates :kind, inclusion: { in: KINDS }
  validates :amount, numericality: { other_than: 0 }

  def as_api_json
    {
      id: id, kind: kind, amount: amount, seconds: seconds, multiplier: multiplier.to_s,
      details: details, reason: reason, project: project_id, created_at: created_at
    }
  end
end
