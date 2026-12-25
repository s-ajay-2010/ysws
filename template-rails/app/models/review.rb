# The live submission of a project to Ari (one row per project, versioned on
# every resubmission). `ari_id` is the submission id Ari returned; a decision
# webhook must name it to apply.
class Review < ApplicationRecord
  STATUSES = %w[pending approved changes rejected].freeze
  belongs_to :project
  validates :status, inclusion: { in: STATUSES }

  def as_api_json
    {
      id: id, project: project_id, ari_id: ari_id, status: status, version: version,
      last_event: last_event, approved_seconds: approved_seconds,
      submitted_at: submitted_at, decided_at: decided_at
    }
  end
end
