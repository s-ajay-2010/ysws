# The ship flow and Ari decisions. `submit` checks a project and hands it to
# Ari; `apply_ari_event` turns a verified webhook into a state change and, on
# approval, exactly one currency credit. Mirrors apps/reviews/services.py.
module Ships
  MAX_APPROVED_MINUTES = 60_000
  DECISION_EVENTS = {
    "review.approved" => "approved", "review.changes" => "changes", "review.rejected" => "rejected"
  }.freeze

  ShipResult = Data.define(:state, :review, :check)
  ApplyResult = Data.define(:handled, :duplicate, :reason, :project_id) do
    def self.of(handled, duplicate: false, reason: "", project_id: nil)
      new(handled: handled, duplicate: duplicate, reason: reason, project_id: project_id)
    end
  end

  module_function

  def submission_problems(project)
    problems = []
    problems << "repo_url" if project.repo_url.blank?
    problems << "demo_url" if project.demo_url.blank?
    problems << "email" if project.user.email.blank?
    problems << "slack_id" if project.user.slack_id.blank?
    if !project.hackatime_links.exists?
      problems << "hackatime"
    elsif project.total_seconds.to_i <= 0
      problems << "hackatime_time"
    end
    problems + ShipFields.missing(project).map { |k| "extra.#{k}" }
  end

  def build_payload(project)
    user = project.user
    maker = {
      "email" => user.email.to_s,
      "name" => user.display_name.presence || user.email.presence || "user #{user.id}",
      "slack_id" => user.slack_id.to_s
    }
    maker["program_minutes"] = project.total_seconds / 60 if project.total_seconds.to_i.positive?
    payload = {
      "external_id" => project.id.to_s, "title" => project.name,
      "description" => project.description.presence || project.name, "maker" => maker,
      "repo_url" => project.repo_url, "demo_url" => project.demo_url,
      "track" => Ysws::Conf.program[:track],
      "meta" => { "program" => Ysws::Conf.program_name, "program_slug" => Ysws::Conf.program_slug }
    }
    payload["meta"]["fields"] = ShipFields.describe(project) if ShipFields.fields.any?
    names = project.hackatime_links.pluck(:name)
    payload["hackatime_projects"] = names if names.any?
    payload
  end

  # A failed check holds the project at needs_checkpoint instead of shipping
  # it; a pass or an inconclusive check goes to Ari, whose reviewer decides.
  def submit(project, actor:, request: nil)
    if Ysws.spec.own_reviews?
      raise ServiceError.new("own_reviews_unsupported",
                             "This backend sends ships to Ari; the own review pipeline isn't available.", status: 501)
    end
    raise ServiceError.new("already_in_review", "This project is already with the reviewers.") if project.state == "in_review"
    raise ServiceError.new("invalid_state", "This project cannot be shipped right now.") unless project.editable?
    if Ysws::Conf.require_verification? && !project.user.is_eligible
      raise ServiceError.new("not_verified",
                             "Verify your Hack Club account before shipping: finish verification at " \
                             "auth.hackclub.com, then sign out and in again.", status: 403)
    end

    outcome = ProjectChecks.run(project)
    if outcome.result.status == "fail"
      state = Project.transaction do
        locked = Project.lock.find(project.id)
        locked.save! if locked.transition(:request_changes)
        locked.state
      end
      return ShipResult.new(state: state, review: nil, check: outcome)
    end

    project.reload
    problems = submission_problems(project)
    if problems.any?
      raise ServiceError.new("incomplete_submission", "This project is missing something the reviewers need.",
                             fields: problems)
    end

    Project.transaction do
      locked = Project.lock.includes(:user).find(project.id)
      # Built under the row lock, so what Ari reviews matches what is stored.
      payload = build_payload(locked)
      review = Review.lock.find_by(project_id: locked.id)
      raise ServiceError.new("already_in_review", "This project is already with the reviewers.") if review&.status == "pending"
      raise ServiceError.new("invalid_state", "This project cannot be shipped right now.") unless locked.transition(:mark_submitted)

      # The row lock is held across the Ari call on purpose: Ari dedupes on
      # external_id, so a reply lost after Ari accepted it is recovered by
      # shipping again.
      ari_id = Ari.submit_ship(payload)
      locked.save!
      review ||= Review.new(project: locked, version: 0)
      review.assign_attributes(ari_id: ari_id, status: "pending", last_event: "", approved_seconds: nil,
                               decided_at: nil, submitted_at: Time.current, version: review.version + 1)
      review.save!
      AuditEvent.record!(AuditEvent::REVIEW_SUBMITTED, actor: actor, target: locked, request: request,
                                                      metadata: { ari_id: ari_id, pipeline: "ari", version: review.version, check: outcome.result.status })
      ShipResult.new(state: locked.state, review: review, check: outcome)
    end
  end

  def approved_minutes(payload)
    value = payload["review"].is_a?(Hash) ? payload["review"]["approved_minutes"] : nil
    return 0 unless value.is_a?(Numeric) && value.to_f.finite?

    value.to_i.clamp(0, MAX_APPROVED_MINUTES)
  end

  # Applies one verified webhook, exactly once per delivery id.
  def apply_ari_event(payload, delivery_id:)
    event = payload["event"].to_s
    external_id = payload["external_id"].to_s

    Project.transaction do
      begin
        AriDelivery.transaction(requires_new: true) do
          AriDelivery.create!(delivery_id: delivery_id[0, 128], event: event[0, 64], external_id: external_id[0, 64])
        end
      rescue ActiveRecord::RecordNotUnique
        return ApplyResult.of(true, duplicate: true)
      end

      project = external_id.match?(/\A\d+\z/) ? Project.lock.find_by(id: external_id.to_i) : nil
      return ApplyResult.of(false, reason: "unknown_project") if project.nil?

      review = Review.lock.find_by(project_id: project.id)
      return ApplyResult.of(false, reason: "unknown_review", project_id: project.id) if review.nil?

      status = DECISION_EVENTS[event]
      return ApplyResult.of(false, reason: "ignored_event", project_id: project.id) if status.nil?
      # Our own reviewers decide such a submission; Ari never had it.
      return ApplyResult.of(false, reason: "not_an_ari_review", project_id: project.id) if review.ari_id.blank?
      # A decision for an older submission, or one that doesn't say which.
      return ApplyResult.of(false, reason: "stale_submission", project_id: project.id) if payload["id"].to_s != review.ari_id
      # Only a project waiting on the reviewers can be decided: a late decision
      # must not pay a project that was sent back or rewrite a decided one.
      return ApplyResult.of(false, reason: "invalid_state", project_id: project.id) if project.state != "in_review"

      review.status = status
      review.last_event = event[0, 64]
      review.decided_at = Time.current
      case status
      when "approved"
        seconds = approved_minutes(payload) * 60
        # Never pay for more time than the project logged.
        seconds = [seconds, [project.total_seconds, 0].max].min unless project.total_seconds.nil?
        review.approved_seconds = seconds
        project.transition(:approve)
      when "changes"
        project.transition(:request_changes)
      else
        project.transition(:reject)
      end
      project.save!
      review.save!
      Ledger.credit_ship(user: project.user, project: project, seconds: review.approved_seconds) if status == "approved"
      AuditEvent.record!(AuditEvent::REVIEW_DECIDED, target: project, source: "webhook",
                                                    metadata: { event: event, ari_id: review.ari_id })
      ApplyResult.of(true, project_id: project.id)
    end
  end
end
