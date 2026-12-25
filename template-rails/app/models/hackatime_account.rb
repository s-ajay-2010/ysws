# A user's linked Hackatime account. The access token is encrypted at rest.
class HackatimeAccount < ApplicationRecord
  belongs_to :user
  encrypts :access_token

  def token? = access_token.present?

  def as_api_json
    {
      id: id, hackatime_user_id: hackatime_user_id, scopes: scopes,
      github_username: github_username, trust_level: trust_level, has_token: token?,
      created_at: created_at, updated_at: updated_at
    }
  end
end
