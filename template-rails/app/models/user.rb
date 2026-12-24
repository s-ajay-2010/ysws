# A participant or admin, identified by their Hack Club Auth subject (hca_id).
# There is no local password: the only way in is the OIDC callback.
# Reviewing is a flag (is_reviewer), not a role.
class User < ApplicationRecord
  ROLES = %w[user admin].freeze

  has_many :projects, dependent: :destroy
  has_many :ledger_entries # rows go with the user (ON DELETE CASCADE)
  has_many :orders, dependent: :restrict_with_exception
  has_one :hackatime_account, dependent: :destroy

  validates :hca_id, presence: true, length: { maximum: 191 }
  validates :role, inclusion: { in: ROLES }

  normalizes :email, with: ->(e) { e.strip.downcase.presence }

  def admin? = role == "admin"
  def can_review? = is_reviewer || admin?
  def can_access? = is_active && !is_banned

  def avatar_url
    base = Ysws::Conf.cachet_base_url
    return "" if base.empty? || slack_id.blank?

    "#{base}/users/#{ERB::Util.url_encode(slack_id)}/r"
  end

  def balance = ledger_entries.sum(:amount).to_i

  def as_api_json
    {
      id: id, hca_id: hca_id, display_name: display_name, email: email, slack_id: slack_id,
      role: role, is_reviewer: is_reviewer, is_eligible: is_eligible,
      verification_status: verification_status, is_banned: is_banned, is_active: is_active,
      date_joined: created_at, last_login: last_login_at
    }
  end
end
