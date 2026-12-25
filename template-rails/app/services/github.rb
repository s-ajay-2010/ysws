# Just enough GitHub for the project check: a repository's language bytes
# and file paths. Nothing caller-supplied becomes part of the host.
module Github
  class Error < StandardError
    attr_reader :code

    def initialize(code, message = "GitHub couldn't be read.")
      super(message)
      @code = code
    end
  end

  Ref = Data.define(:owner, :repo) do
    def slug = "#{owner}/#{repo}"
  end

  NAME_RE = /\A[A-Za-z0-9_.-]{1,100}\z/

  module_function

  # "https://github.com/owner/repo(.git)(/...)" -> Ref, or Error.
  def parse_repo_url(url)
    uri = URI(url.to_s.strip)
    unless %w[http https].include?(uri.scheme) && %w[github.com www.github.com].include?(uri.host&.downcase)
      raise Error.new("invalid_repo_url", "Repository must be a github.com link like https://github.com/you/project.")
    end

    owner, repo = uri.path.to_s.split("/").reject(&:empty?)
    repo = repo.to_s.delete_suffix(".git")
    unless owner.to_s.match?(NAME_RE) && repo.match?(NAME_RE) && ![".", ".."].include?(repo)
      raise Error.new("invalid_repo_url", "Repository must be a github.com link like https://github.com/you/project.")
    end

    Ref.new(owner: owner, repo: repo)
  rescue URI::InvalidURIError
    raise Error.new("invalid_repo_url", "Repository must be a github.com link like https://github.com/you/project.")
  end

  def get(path)
    headers = { "Accept" => "application/vnd.github+json", "User-Agent" => "ysws-backend" }
    token = Ysws::Conf.github_token
    headers["Authorization"] = "Bearer #{token}" if token.present?
    res = HttpJson.get("https://api.github.com#{path}", headers: headers, timeout: 10)
    raise Error.new("not_found", "That repository doesn't exist or is private.") if res.status == 404
    raise Error.new("rate_limited", "GitHub's rate limit was hit; try again later.") if [403, 429].include?(res.status)
    raise Error.new("unavailable") if res.status >= 400 || res.body == :invalid

    res.body
  rescue HttpJson::Error
    raise Error.new("unavailable")
  end

  def languages(ref)
    data = get("/repos/#{ref.slug}/languages")
    data.is_a?(Hash) ? data.select { |_, v| v.is_a?(Numeric) } : {}
  end

  def tree(ref)
    data = get("/repos/#{ref.slug}/git/trees/HEAD?recursive=1")
    entries = data.is_a?(Hash) ? Array(data["tree"]) : []
    entries.filter_map { |e| e["path"] if e.is_a?(Hash) && e["type"] == "blob" }
  end
end
