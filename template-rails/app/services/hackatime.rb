# Hackatime: the OAuth link (PKCE, one identity per account), the project
# list and coding stats. Mirrors apps/hackatime/{client,services}.py.
module Hackatime
  SCOPES = %w[profile read].freeze

  class Error < StandardError
    attr_reader :code

    def initialize(code, message = "Hackatime is unreachable.")
      super(message)
      @code = code
    end
  end

  class StateMismatch < StandardError; end
  class IdentityInUse < StandardError; end
  class NotLinked < StandardError; end

  Project = Data.define(:name, :total_seconds)
  Stats = Data.define(:languages, :total_seconds)

  module_function

  def conf = Ysws::Conf

  def request(path, access_token: nil, params: nil, form: nil)
    url = "#{conf.hackatime_api_base}#{path}"
    headers = access_token ? { "Authorization" => "Bearer #{access_token}" } : {}
    res = if form
            HttpJson.post_form(url, form, headers: headers, timeout: conf.hackatime_timeout)
          else
            HttpJson.get(url, headers: headers, params: params, timeout: conf.hackatime_timeout)
          end
    raise Error.new("request_failed", "Hackatime rejected the request.") if res.status >= 400
    raise Error.new("invalid_response", "Hackatime returned invalid JSON.") if res.body == :invalid

    res.body
  rescue HttpJson::Error
    raise Error.new("unavailable")
  end

  def authorization_url(state:, code_challenge:)
    raise Error.new("not_configured", "Hackatime sign-in is not configured.") if conf.hackatime_client_id.empty?

    query = {
      client_id: conf.hackatime_client_id, redirect_uri: conf.hackatime_redirect_uri,
      response_type: "code", scope: SCOPES.join(" "), state: state,
      code_challenge: code_challenge, code_challenge_method: "S256"
    }
    "#{conf.hackatime_api_base}/oauth/authorize?#{URI.encode_www_form(query)}"
  end

  def exchange_code(code:, code_verifier:)
    form = {
      "client_id" => conf.hackatime_client_id, "code" => code,
      "redirect_uri" => conf.hackatime_redirect_uri, "grant_type" => "authorization_code",
      "code_verifier" => code_verifier
    }
    form["client_secret"] = conf.hackatime_client_secret if conf.hackatime_client_secret.present?
    data = request("/oauth/token", form: form)
    raise Error.new("invalid_response", "Hackatime returned no access token.") unless data.is_a?(Hash) && data["access_token"].present?

    data
  end

  def fetch_profile(token)
    data = request("/api/v1/authenticated/me", access_token: token)
    raise Error.new("invalid_response", "Hackatime returned an invalid profile.") unless data.is_a?(Hash)

    data
  end

  def fetch_projects(token, since: conf.hackatime_start_date)
    data = request("/api/v1/authenticated/projects", access_token: token,
                                                     params: since ? { start_date: since.iso8601 } : nil)
    list = data.is_a?(Hash) ? data["projects"] : nil
    list.is_a?(Array) ? list.select { |p| p.is_a?(Hash) } : []
  end

  def project_list(token)
    fetch_projects(token).filter_map do |raw|
      name = raw["name"]
      next unless name.is_a?(String) && name.strip.present?

      seconds = raw["total_seconds"]
      Project.new(name: name, total_seconds: seconds.is_a?(Numeric) && seconds.positive? ? seconds.to_i : 0)
    end.sort_by { |p| [-p.total_seconds, p.name.downcase] }
  end

  def fetch_stats(token, user_id, projects: nil, since: conf.hackatime_start_date)
    params = { features: "languages" }
    if projects&.any?
      # The filter is comma separated: such a name would widen it.
      raise Error.new("invalid_request", "A project name contains a comma.") if projects.any? { |n| n.include?(",") }

      params[:filter_by_project] = projects.join(",")
    end
    params[:start_date] = since.iso8601 if since
    body = request("/api/v1/users/#{ERB::Util.url_encode(user_id)}/stats", access_token: token, params: params)
    body = {} unless body.is_a?(Hash)
    payload = body["data"].is_a?(Hash) ? body["data"] : body
    languages = {}
    Array(payload["languages"]).each do |entry|
      next unless entry.is_a?(Hash) && entry["name"].is_a?(String) && entry["total_seconds"].is_a?(Numeric)

      languages[entry["name"]] = entry["total_seconds"].to_f
    end
    total = payload["total_seconds"]
    Stats.new(languages: languages, total_seconds: total.is_a?(Numeric) ? total.to_i : nil)
  end

  # -- link flow ------------------------------------------------------------------
  def start_connection(session)
    verifier, challenge = HackClubAuth.pkce_pair
    state = HackClubAuth.random_token
    session[:hackatime_state] = state
    session[:hackatime_verifier] = verifier
    authorization_url(state: state, code_challenge: challenge)
  end

  def complete_connection(user:, code:, state:, session:, request: nil)
    expected = session.delete(:hackatime_state).to_s
    verifier = session.delete(:hackatime_verifier).to_s
    raise StateMismatch if expected.empty? || state.empty? || !ActiveSupport::SecurityUtils.secure_compare(state, expected)

    tokens = exchange_code(code: code, code_verifier: verifier)
    profile = fetch_profile(tokens["access_token"])
    hackatime_id = profile["id"].to_s
    HackatimeAccount.transaction do
      account = store_connection(user: user, hackatime_id: hackatime_id, tokens: tokens, profile: profile)
      AuditEvent.record!(AuditEvent::HACKATIME_CONNECTED, actor: user, target: user, request: request,
                                                         metadata: { hackatime_user_id: account.hackatime_user_id, scopes: account.scopes })
      account
    end
  rescue ActiveRecord::RecordNotUnique
    # Two callbacks for the same identity raced past the check below.
    raise IdentityInUse
  end

  # One Hackatime identity backs one account: a shared identity could ship
  # the same hours twice. Disconnecting keeps the identity, so it stays claimed.
  def store_connection(user:, hackatime_id:, tokens:, profile:)
    if hackatime_id.present? && HackatimeAccount.where(hackatime_user_id: hackatime_id).where.not(user_id: user.id).exists?
      raise IdentityInUse
    end

    account = HackatimeAccount.lock.find_or_create_by!(user: user)
    if account.hackatime_user_id.present? && hackatime_id.present? && hackatime_id != account.hackatime_user_id
      # Swapping identities would free the old one for another account.
      raise IdentityInUse
    end

    trust = profile["trust_factor"]
    account.update!(
      hackatime_user_id: hackatime_id.presence || account.hackatime_user_id,
      access_token: tokens["access_token"].to_s,
      scopes: tokens["scope"].to_s[0, 256],
      github_username: (profile["github_username"].presence || account.github_username).to_s[0, 128],
      slack_id: (profile["slack_id"].presence || account.slack_id).to_s[0, 64],
      trust_level: ((trust.is_a?(Hash) && trust["trust_level"].presence) || account.trust_level).to_s[0, 32]
    )
    account
  end

  def disconnect(user:, request: nil)
    account = HackatimeAccount.find_by(user: user)
    return unless account&.token?

    account.update!(access_token: "", scopes: "")
    AuditEvent.record!(AuditEvent::HACKATIME_DISCONNECTED, actor: user, target: user, request: request)
  end

  def linked_account(user)
    account = HackatimeAccount.find_by(user: user)
    raise NotLinked, "No Hackatime account is linked." unless account&.token?

    account
  end

  def list_projects(user:) = project_list(linked_account(user).access_token)
end
