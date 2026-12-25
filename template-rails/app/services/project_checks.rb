# The only place that decides whether a project meets the program's rules.
# It gathers language data (GitHub byte counts first, Hackatime seconds as a
# fallback), runs the pure rule engine and stores the verdict on the project.
# Mirrors apps/projects/{checks,services}.py (PROJECT_CHECKS hooks excepted).
module ProjectChecks
  Result = Data.define(:status, :reasons, :metrics)
  Outcome = Data.define(:result, :source, :github_error) do
    def as_json(*)
      out = { status: result.status, source: source, reasons: result.reasons, metrics: result.metrics }
      out[:github_error] = github_error if github_error
      out
    end
  end

  module_function

  def conf = Ysws::Conf

  def norm(names) = names.map { |n| n.to_s.strip.downcase }.reject(&:empty?).to_set

  def pct(value, digits = 1) = format("%.#{digits}f%%", value * 100)

  def label(names)
    out = names.map(&:to_s).sort.join("/")
    out.empty? ? "on-topic languages" : out
  end

  # languages: {name => bytes or seconds}; file_paths: nil when unknown.
  def evaluate(languages:, file_paths:, total_seconds:)
    ignored = norm(conf.ignore_langs)
    weights = Hash.new(0.0)
    (languages || {}).each do |name, amount|
      key = name.to_s.strip.downcase
      next if key.empty? || ignored.include?(key)

      weights[key] += [amount.to_f, 0.0].max
    end
    required = norm(conf.lang_required)
    capped = norm(conf.lang_capped)
    min_ratio = conf.lang_min_ratio
    capped_max = conf.lang_capped_max_ratio
    total = weights.values.sum
    on_topic = weights.sum { |k, v| required.include?(k) ? v : 0 }
    capped_amount = weights.sum { |k, v| capped.include?(k) ? v : 0 }
    metrics = {
      total: total,
      language_ratio: total.positive? ? on_topic / total : 0.0,
      capped_ratio: total.positive? ? capped_amount / total : 0.0
    }
    extensions = conf.source_extensions
    if file_paths
      metrics[:total_files] = file_paths.size
      metrics[:source_files] = file_paths.count { |p| extensions.any? { |e| p.downcase.end_with?(e) } } if extensions.any?
    end

    reasons = []
    inconclusive = false
    uses_languages = (required.any? && min_ratio.positive?) || (capped.any? && capped_max < 1.0)
    if uses_languages
      if total <= 0
        inconclusive = true
      else
        if required.any? && min_ratio.positive? && on_topic / total < min_ratio
          reasons << "#{label(conf.lang_required)} is #{pct(on_topic / total)} of the code; #{pct(min_ratio, 0)} is required"
        end
        if capped.any? && capped_amount / total > capped_max
          reasons << "#{label(conf.lang_capped)} is #{pct(capped_amount / total)} of the code; at most #{pct(capped_max, 0)} allowed"
        end
      end
    end

    min_files = conf.min_source_files
    if min_files.positive? && metrics[:source_files].is_a?(Integer) && metrics[:source_files] < min_files
      reasons << "only #{metrics[:source_files]} source files (#{extensions.join(', ')}) found (minimum #{min_files})"
    end

    min_hours = conf.min_ship_hours
    if min_hours.positive? && !total_seconds.nil? && total_seconds < min_hours * 3600
      reasons << "#{format('%.1f', total_seconds / 3600.0)} hours logged; at least #{min_hours.to_s.sub(/\.0\z/, '')} are required"
    end

    return Result.new("fail", reasons, metrics) if reasons.any?
    return Result.new("inconclusive", ["no language data available"], metrics) if inconclusive

    Result.new("pass", [], metrics)
  end

  def from_github(project)
    return [{}, [], nil] if project.repo_url.blank?

    ref = Github.parse_repo_url(project.repo_url)
    [Github.languages(ref), Github.tree(ref), nil]
  rescue Github::Error => e
    Rails.logger.warn("github check failed: project=#{project.id} code=#{e.code}")
    [{}, [], e.code]
  end

  def from_hackatime(project)
    names = project.hackatime_links.pluck(:name)
    return [{}, nil] if names.empty?

    account = HackatimeAccount.find_by(user_id: project.user_id)
    return [{}, nil] unless account&.token? && account.hackatime_user_id.present?

    stats = Hackatime.fetch_stats(account.access_token, account.hackatime_user_id, projects: names)
    [stats.languages, stats.total_seconds]
  rescue Hackatime::Error => e
    Rails.logger.warn("hackatime check failed: project=#{project.id} code=#{e.code}")
    [{}, nil]
  end

  def run(project)
    gh_languages, paths, gh_error = from_github(project)
    ht_languages, total_seconds = from_hackatime(project)
    source = if gh_languages.any? then "github" elsif ht_languages.any? then "hackatime" else "none" end
    result = evaluate(languages: gh_languages.presence || ht_languages,
                      file_paths: paths.presence, total_seconds: total_seconds)
    attrs = {
      check_status: result.status, check_reasons: result.reasons,
      language_ratio: result.metrics[:language_ratio], source_files: result.metrics[:source_files],
      total_files: result.metrics[:total_files], last_checked_at: Time.current
    }
    attrs[:total_seconds] = total_seconds unless total_seconds.nil?
    project.update!(attrs)
    Outcome.new(result: result, source: source, github_error: gh_error)
  end
end
