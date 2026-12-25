# Links exactly a set of the owner's Hackatime projects to one project.
module HackatimeLinks
  module_function

  def set!(project, names)
    wanted = names.map { |n| n.to_s.strip }.reject(&:empty?).uniq.sort
    raise ServiceError.new("invalid", "Pick at least one Hackatime project.", status: 400) if wanted.empty?

    # The check sends these names to Hackatime joined by commas.
    if (bad = wanted.find { |n| n.include?(",") })
      raise ServiceError.new("invalid", "\"#{bad}\" has a comma in its name, which Hackatime can't filter on. " \
                                        "Rename the project in Hackatime, then pick it again.", status: 400)
    end

    taken = HackatimeLink.joins(:project).where(user_id: project.user_id, name: wanted)
                         .where.not(project_id: project.id).order(:name).pick(:name, "projects.name")
    raise ServiceError.new("invalid", "\"#{taken[0]}\" is already linked to your project \"#{taken[1]}\".", status: 400) if taken

    Project.transaction do
      # The same row lock Ships.submit holds: links can't change while a
      # submission is being built.
      locked = Project.lock.find(project.id)
      raise ServiceError.new("invalid", "Hackatime projects can't change once the project is shipped.", status: 400) unless locked.editable?

      locked.hackatime_links.where.not(name: wanted).delete_all
      have = locked.hackatime_links.pluck(:name)
      (wanted - have).each { |name| locked.hackatime_links.create!(name: name) }
    end
  rescue ActiveRecord::RecordNotUnique
    raise ServiceError.new("invalid", "One of those Hackatime projects was just linked elsewhere. Reload and try again.", status: 400)
  end
end
