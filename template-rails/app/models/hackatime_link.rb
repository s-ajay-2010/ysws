# One Hackatime project counted towards one program project. `user_id`
# repeats the project's owner so the database can refuse the same Hackatime
# project on two of one person's projects.
class HackatimeLink < ApplicationRecord
  belongs_to :project
  belongs_to :user

  before_validation { self.user_id = project&.user_id }
end
