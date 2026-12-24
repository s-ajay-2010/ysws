# A paid order. The money lives in the ledger; the order records what it was
# charged and refunded. `state` only changes through #transition.
class Order < ApplicationRecord
  STATES = %w[pending fulfilled cancelled refunded].freeze
  FULFILLMENT_METHODS = %w[hcb physical_hq physical_local].freeze
  TRANSITIONS = {
    fulfill: { from: %w[pending], to: "fulfilled" },
    cancel: { from: %w[pending], to: "cancelled" },
    refund: { from: %w[pending fulfilled], to: "refunded" }
  }.freeze

  belongs_to :user
  belongs_to :item, class_name: "ShopItem"
  belongs_to :fulfilled_by, class_name: "User", optional: true

  validates :state, inclusion: { in: STATES }

  def transition(name)
    rule = TRANSITIONS.fetch(name)
    return false unless rule[:from].include?(state)

    self.state = rule[:to]
    true
  end

  def as_api_json
    {
      id: id, user: user_id, item: item.as_api_json, quantity: quantity, unit_price: unit_price,
      total_amount: total_amount, state: state, refunded_amount: refunded_amount,
      placed_at: placed_at, created_at: created_at, updated_at: updated_at,
      fulfilled_at: fulfilled_at, fulfillment_method: fulfillment_method,
      fulfilled_by_name: fulfilled_by_name, cancelled_at: cancelled_at, closed_at: closed_at
    }
  end
end
