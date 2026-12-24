# Shop use cases: place, fulfil, cancel and refund an order.
#
# Each is one transaction that locks the rows it touches. Placing an order
# locks the buyer first, so two concurrent orders can't both read the same
# balance, then the item, so stock can't be oversold. The ledger write is in
# the same transaction, so a failed order never leaves a charge behind.
# Mirrors apps/shop/services.py.
module Shop
  MAX_QUANTITY = 10
  MAX_IDEMPOTENCY_KEY = 64

  OrderResult = Data.define(:order, :created)

  module_function

  def open? = Ysws::Conf.shop_enabled?

  def create_order(user:, item_id:, quantity:, idempotency_key: nil, request: nil)
    raise ServiceError.new("shop_closed", "The shop is closed.", status: 403) unless open?
    unless quantity.is_a?(Integer) && quantity.between?(1, MAX_QUANTITY)
      raise ServiceError.new("invalid_quantity", "Quantity must be between 1 and #{MAX_QUANTITY}.",
                             status: 400, fields: ["quantity"])
    end
    key = idempotency_key.to_s.strip
    if key.length > MAX_IDEMPOTENCY_KEY
      raise ServiceError.new("invalid_idempotency_key",
                             "Idempotency-Key must be at most #{MAX_IDEMPOTENCY_KEY} characters.", status: 400)
    end

    User.transaction do
      # Every spend serialises on the buyer's row.
      buyer = User.lock.find(user.id)
      if key.present? && (existing = Order.find_by(user_id: buyer.id, idempotency_key: key))
        return OrderResult.new(order: existing, created: false)
      end

      item = ShopItem.lock.find_by(id: item_id)
      raise ServiceError.new("not_found", "That item does not exist.", status: 404) if item.nil?
      raise ServiceError.new("item_unavailable", "That item is no longer available.") if !item.is_active || item.price < 1
      raise ServiceError.new("out_of_stock", "There is not enough stock for that quantity.") if item.stock < quantity

      total = item.price * quantity
      if Ledger.balance_for(buyer) < total
        raise ServiceError.new("insufficient_balance", "You do not have enough currency for this order.",
                               fields: %w[item_id quantity])
      end

      order = Order.create!(user: buyer, item: item, quantity: quantity, unit_price: item.price,
                            total_amount: total, idempotency_key: key, placed_at: Time.current)
      item.update!(stock: item.stock - quantity)
      Ledger.charge(user: buyer, amount: total, reason: "Order ##{order.id}: #{item.name}",
                    idempotency_key: "order:#{order.id}:charge")
      AuditEvent.record!(AuditEvent::ORDER_PLACED, actor: buyer, target: order, request: request,
                                                  metadata: { item: item.id, quantity: quantity, amount: total })
      OrderResult.new(order: order, created: true)
    end
  end

  def fulfillment_method(method, physical_from = "")
    method = method.to_s.strip.downcase
    from = physical_from.to_s.strip.downcase
    return "hcb" if method == "hcb"
    if method == "physical"
      return "physical_#{from}" if %w[hq local].include?(from)

      raise ServiceError.new("invalid_fulfillment", "Say whether a physical order goes out from HQ or locally.",
                             status: 400, fields: ["physical_from"])
    end
    raise ServiceError.new("invalid_fulfillment", "Choose how the order is fulfilled: HCB or physical.",
                           status: 400, fields: ["method"])
  end

  def locked_order(order_id)
    Order.lock.includes(:item, :user).find_by(id: order_id) ||
      raise(ServiceError.new("not_found", "That order does not exist.", status: 404))
  end

  # No admin moves money on, or fulfils, their own order.
  def refuse_own!(order, actor, verb)
    return unless actor && actor.id == order.user_id

    raise ServiceError.new("own_order", "You can't #{verb} your own order; ask another admin.", status: 403)
  end

  def fulfill(order_id, actor:, method:, request: nil)
    Order.transaction do
      order = locked_order(order_id)
      refuse_own!(order, actor, "fulfil")
      raise ServiceError.new("invalid_state", "Only a pending order can be fulfilled.") unless order.transition(:fulfill)

      name = (actor.display_name.presence || actor.email.presence || "user #{actor.id}")[0, 150]
      order.update!(fulfilled_at: Time.current, fulfillment_method: method, fulfilled_by: actor, fulfilled_by_name: name)
      AuditEvent.record!(AuditEvent::ORDER_FULFILLED, actor: actor, target: order, request: request,
                                                     metadata: { method: method, fulfilled_by_name: name })
      order
    end
  end

  def cancel(order_id, actor:, request: nil)
    Order.transaction do
      order = locked_order(order_id)
      refuse_own!(order, actor, "cancel")
      raise ServiceError.new("invalid_state", "Only a pending order can be cancelled.") unless order.transition(:cancel)

      return_funds(order, actor: actor, request: request, action: AuditEvent::ORDER_CANCELLED)
    end
  end

  def refund(order_id, actor:, request: nil)
    Order.transaction do
      order = locked_order(order_id)
      refuse_own!(order, actor, "refund")
      raise ServiceError.new("invalid_state", "Only a pending or fulfilled order can be refunded.") unless order.transition(:refund)

      return_funds(order, actor: actor, request: request, action: AuditEvent::ORDER_REFUNDED)
    end
  end

  # Restocks the item and puts the currency back, exactly once.
  def return_funds(order, actor:, request:, action:)
    item = ShopItem.lock.find_by(id: order.item_id)
    item&.update!(stock: item.stock + order.quantity)
    verb = action == AuditEvent::ORDER_CANCELLED ? "Cancelled" : "Refunded"
    Ledger.refund(user: order.user, amount: order.total_amount, reason: "#{verb} order ##{order.id}: #{order.item.name}",
                  idempotency_key: "order:#{order.id}:refund")
    now = Time.current
    order.update!(refunded_amount: order.total_amount, closed_at: now,
                  cancelled_at: action == AuditEvent::ORDER_CANCELLED ? now : order.cancelled_at)
    AuditEvent.record!(action, actor: actor, target: order, request: request,
                               metadata: { amount: order.total_amount, quantity: order.quantity })
    order
  end
end
