# Role and account-state changes. Each locks the target row, checks the
# actor and writes an audit row in the same transaction, so a role never
# changes without a record of who changed it. `actor: nil` is the system.
module Roles
  class Forbidden < ServiceError
    def initialize(message) = super("forbidden", message, status: 403)
  end

  module_function

  def set_role!(actor:, target:, role:, reason: "", request: nil, source: nil)
    raise ServiceError.new("invalid", "Role must be one of: #{User::ROLES.join(', ')}.", status: 400, fields: ["role"]) unless User::ROLES.include?(role)
    raise Forbidden, "Only admins can change roles." if actor && !actor.admin?
    raise Forbidden, "Admins cannot change their own role." if actor && actor.id == target.id

    User.transaction do
      locked = User.lock.find(target.id)
      return locked if locked.role == role

      previous = locked.role
      locked.update!(role: role)
      AuditEvent.record!(AuditEvent::ACCOUNT_ROLE_CHANGED, actor: actor, target: locked, request: request,
                                                          source: source, metadata: { from: previous, to: role, reason: reason })
      locked
    end
  end

  def ban!(actor:, target:, reason:, request: nil)
    raise ServiceError.new("invalid", "A ban reason is required.", status: 400, fields: ["reason"]) if reason.to_s.strip.empty?
    raise Forbidden, "Only admins can ban users." if actor && !actor.admin?
    raise Forbidden, "Admins cannot ban themselves." if actor && actor.id == target.id

    User.transaction do
      locked = User.lock.find(target.id)
      return locked if locked.is_banned

      locked.update!(is_banned: true, banned_reason: reason.strip[0, 300])
      AuditEvent.record!(AuditEvent::ACCOUNT_BANNED, actor: actor, target: locked, request: request,
                                                    metadata: { reason: reason.strip[0, 300] })
      locked
    end
  end

  def unban!(actor:, target:, request: nil)
    raise Forbidden, "Only admins can unban users." if actor && !actor.admin?

    User.transaction do
      locked = User.lock.find(target.id)
      return locked unless locked.is_banned

      locked.update!(is_banned: false, banned_reason: "")
      AuditEvent.record!(AuditEvent::ACCOUNT_UNBANNED, actor: actor, target: locked, request: request)
      locked
    end
  end
end
