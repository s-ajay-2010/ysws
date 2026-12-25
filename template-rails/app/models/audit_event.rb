# Append-only audit log: who did what, to which object, under which request.
# Every money movement and role change writes one row in the same transaction.
class AuditEvent < ApplicationRecord
  include AppendOnly

  AUTH_LOGIN_SUCCEEDED = "auth.login_succeeded"
  AUTH_LOGIN_FAILED = "auth.login_failed"
  AUTH_SIGNUP_BLOCKED = "auth.signup_blocked"
  AUTH_LOGOUT = "auth.logout"
  ACCOUNT_CREATED = "account.created"
  ACCOUNT_UPDATED = "account.updated"
  ACCOUNT_ROLE_CHANGED = "account.role_changed"
  ACCOUNT_BANNED = "account.banned"
  ACCOUNT_UNBANNED = "account.unbanned"
  HACKATIME_CONNECTED = "hackatime.connected"
  HACKATIME_DISCONNECTED = "hackatime.disconnected"
  HACKATIME_CONNECTION_FAILED = "hackatime.connection_failed"
  REVIEW_SUBMITTED = "review.submitted"
  REVIEW_DECIDED = "review.decided"
  LEDGER_CREDITED = "ledger.credited"
  ORDER_PLACED = "shop.order_placed"
  ORDER_FULFILLED = "shop.order_fulfilled"
  ORDER_CANCELLED = "shop.order_cancelled"
  ORDER_REFUNDED = "shop.order_refunded"

  SECRET_MARKERS = %w[token secret password authorization cookie code_verifier].freeze

  belongs_to :actor, class_name: "User", optional: true

  # Writes one row. `request` adds the IP, user agent and request id.
  def self.record!(action, actor: nil, target: nil, request: nil, metadata: {}, source: nil)
    metadata = metadata.deep_stringify_keys
    leaked = metadata.keys.select { |k| SECRET_MARKERS.any? { |m| k.downcase.include?(m) } }
    raise ArgumentError, "audit metadata must not hold secrets (#{leaked.join(', ')})" if leaked.any?

    create!(
      action: action,
      source: source || (request ? "web" : "system"),
      actor: actor,
      actor_role: actor&.role.to_s,
      target_type: target ? target.class.name.underscore : "",
      target_id: target&.id.to_s,
      request_id: request&.request_id.to_s[0, 64],
      ip_address: request&.remote_ip,
      user_agent: request&.user_agent.to_s[0, 256],
      metadata: metadata
    )
  end

  # For failure paths: never let a failed audit write hide the real error.
  def self.try_record(action, **kwargs)
    record!(action, **kwargs)
  rescue StandardError => e
    Rails.logger.warn("audit write failed: #{e.class}")
    nil
  end
end
