# Creates or refreshes the local user for a verified Hack Club Auth identity.
# Identity is the `sub` claim; profile fields only ever come from the
# provider, never from request data. Mirrors apps/accounts/services.py.
module Accounts
  ADDRESS_FIELDS = {
    "street_address" => :address_street, "locality" => :address_city, "region" => :address_region,
    "postal_code" => :address_postal_code, "country" => :address_country
  }.freeze

  module_function

  def claim_text(claims, *names)
    names.each do |name|
      value = claims[name]
      return value.strip if value.is_a?(String) && value.strip.present?
    end
    ""
  end

  # A missing or street-less address claim means "not shared", never "erase".
  def claim_address(claims)
    claim = claims["address"]
    return {} unless claim.is_a?(Hash)

    address = ADDRESS_FIELDS.to_h { |name, field| [field, claim_text(claim, name)] }
    address[:address_street].present? ? address : {}
  end

  def eligible?(claims)
    Ysws::Conf.hackclub_eligible_statuses.include?(claim_text(claims, "verification_status").downcase)
  end

  # Returns [user, created].
  def sync_from_claims(claims, request: nil)
    subject = claims["sub"].to_s
    values = {
      email: claim_text(claims, "email").downcase.presence,
      display_name: claim_text(claims, "name", "preferred_username")[0, 150],
      slack_id: claim_text(claims, "slack_id").presence,
      verification_status: claim_text(claims, "verification_status")[0, 32],
      **claim_address(claims)
    }
    eligible = eligible?(claims)

    User.transaction do
      user = User.lock.find_by(hca_id: subject)
      if user.nil?
        # A recycled email or Slack ID must not block sign-in, nor be stolen.
        %i[email slack_id].each do |field|
          values[field] = nil if values[field] && User.exists?(field => values[field])
        end
        user = User.create!(hca_id: subject, is_eligible: eligible, **values)
        AuditEvent.record!(AuditEvent::ACCOUNT_CREATED, actor: user, target: user, request: request,
                                                         metadata: { source: "hackclub_auth" })
        return [user, true]
      end

      updates = {}
      values.each do |field, new_value|
        next if new_value.blank? || user[field] == new_value
        next if %i[email slack_id].include?(field) && User.where(field => new_value).where.not(id: user.id).exists?

        updates[field] = new_value
      end
      updates[:is_eligible] = eligible if user.is_eligible != eligible
      if updates.any?
        user.update!(updates)
        AuditEvent.record!(AuditEvent::ACCOUNT_UPDATED, actor: user, target: user, request: request,
                                                         metadata: { fields: updates.keys.map(&:to_s).sort })
      end
      [user, false]
    end
  end
end
