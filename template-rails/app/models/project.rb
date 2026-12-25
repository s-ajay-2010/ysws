# A participant's project. `state` only changes through #transition!, which
# follows the same state machine as the Django backend.
class Project < ApplicationRecord
  STATES = %w[draft in_review needs_checkpoint approved rejected].freeze
  EDITABLE_STATES = %w[draft needs_checkpoint rejected].freeze
  TRANSITIONS = {
    mark_submitted: { from: %w[draft needs_checkpoint rejected], to: "in_review" },
    request_changes: { from: %w[draft in_review rejected], to: "needs_checkpoint" },
    approve: { from: %w[in_review], to: "approved" },
    reject: { from: %w[in_review], to: "rejected" }
  }.freeze

  belongs_to :user
  has_many :hackatime_links, -> { order(:name) }, dependent: :destroy
  has_many :ledger_entries, dependent: :restrict_with_exception
  has_one :review, dependent: :destroy

  validates :state, inclusion: { in: STATES }
  attr_readonly :user_id

  # Applies a named transition in memory; false when the current state forbids it.
  def transition(name)
    rule = TRANSITIONS.fetch(name)
    return false unless rule[:from].include?(state)

    self.state = rule[:to]
    true
  end

  # Whether the owner may still change it or ship it again: never while the
  # reviewers have it, after approval, or once it was paid (its Hackatime
  # links stand for hours already credited).
  def editable?
    EDITABLE_STATES.include?(state) && !ledger_entries.exists?
  end

  def hackatime_names = hackatime_links.map(&:name)

  def as_api_json
    {
      id: id, user: user_id, name: name, description: description, repo_url: repo_url,
      demo_url: demo_url, extra: extra, hackatime_projects: hackatime_names, cover_url: nil,
      state: state, check_status: check_status, check_reasons: check_reasons,
      language_ratio: language_ratio, total_seconds: total_seconds, source_files: source_files,
      total_files: total_files, last_checked_at: last_checked_at, reviewer_notes: reviewer_notes,
      created_at: created_at, updated_at: updated_at
    }
  end
end
