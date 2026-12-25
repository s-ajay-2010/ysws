module Api
  module V1
    # A participant's projects. Admins (and reviewers) read everyone's; only
    # the owner may change, check or ship one. Writes to someone else's
    # project answer 403, reads of it 404.
    class ProjectsController < ApplicationController
      OWNER_ACTIONS = %i[update destroy hackatime check ship].freeze
      WRITABLE = %w[name description repo_url demo_url extra].freeze

      before_action :require_user!
      before_action :load_owned_project, only: OWNER_ACTIONS
      before_action :refuse_locked, only: %i[update destroy hackatime check]

      rate_limit to: 30, within: 1.hour, only: :ship, by: -> { current_user&.id || request.remote_ip },
                 with: -> { rate_limited }, name: "project_ship"
      rate_limit to: 60, within: 1.hour, only: :check, by: -> { current_user&.id || request.remote_ip },
                 with: -> { rate_limited }, name: "project_check"

      def index
        render json: paginate(visible.includes(:hackatime_links), &:as_api_json)
      end

      def show
        render json: visible.find(params[:id]).as_api_json
      end

      def create
        project = current_user.projects.new
        return unless assign(project, partial: false)

        project.save!
        render json: project.as_api_json, status: :created
      end

      def update
        return unless assign(@project, partial: request.patch?)

        @project.save!
        render json: @project.reload.as_api_json
      end

      def destroy
        @project.destroy!
        head :no_content
      end

      # PUT {"names": [...]}: link exactly these of the owner's Hackatime projects.
      def hackatime
        names = body["names"]
        unless names.is_a?(Array) && names.all?(String)
          return render_error("invalid", "Send names as a list of strings.", :bad_request)
        end

        available = begin
          Hackatime.list_projects(user: current_user).map(&:name)
        rescue Hackatime::NotLinked
          return render_error("hackatime_not_linked", "Connect Hackatime first.", :conflict)
        rescue Hackatime::Error
          return render_error("hackatime_unavailable", "Hackatime isn't answering right now.", :service_unavailable)
        end
        unknown = (names.map(&:strip) - available - [""]).uniq.sort
        return render_error("invalid", "\"#{unknown.first}\" is not one of your Hackatime projects.", :bad_request) if unknown.any?

        HackatimeLinks.set!(@project, names)
        render json: @project.reload.as_api_json
      end

      def check
        render json: ProjectChecks.run(@project).as_json
      end

      def ship
        result = Ships.submit(@project, actor: current_user, request: request)
        data = { state: result.state, check: result.check.as_json }
        data[:review] = result.review.as_api_json if result.review
        render json: data
      rescue Ari::Error => e
        Rails.logger.warn("ari submission failed: #{e.code}")
        render_error("review_unavailable", e.message, e.status || :bad_gateway)
      end

      private

      def visible
        scope = Project.includes(:hackatime_links)
        current_user.can_review? ? scope : scope.where(user_id: current_user.id)
      end

      def load_owned_project
        return if performed?

        @project = Project.find(params[:id])
        return if @project.user_id == current_user.id

        render_error("permission_denied", "You do not have permission to perform this action.", :forbidden)
      end

      def refuse_locked
        return if performed? || @project.editable?

        render_error("project_locked", "This project was shipped, so it can't be changed or deleted.", :conflict)
      end

      # Validates and applies the writable fields, DRF style: server-owned
      # fields are ignored; on failure it renders {field: [message]} and
      # returns false.
      def assign(project, partial:)
        errors = {}
        data = body.slice(*WRITABLE)

        if data.key?("name") || !partial
          name = data["name"].to_s.strip
          if name.empty? then errors["name"] = ["Name is required."]
          elsif name.length > 120 then errors["name"] = ["Ensure this field has no more than 120 characters."]
          else project.name = name
          end
        end
        project.description = data["description"].to_s if data.key?("description")
        if data.key?("repo_url")
          value = data["repo_url"].to_s.strip
          if value.empty?
            project.repo_url = ""
          else
            begin
              project.repo_url = "https://github.com/#{Github.parse_repo_url(value).slug}"
            rescue Github::Error => e
              errors["repo_url"] = [e.message]
            end
          end
        end
        if data.key?("demo_url")
          value = data["demo_url"].to_s.strip
          if value.empty? || ShipFields.http_url?(value)
            project.demo_url = value[0, 500]
          else
            errors["demo_url"] = ["Demo URL must be an http or https link."]
          end
        end
        if data.key?("extra")
          begin
            project.extra = ShipFields.clean(data["extra"], project.extra)
          rescue ShipFields::Invalid => e
            errors["extra"] = e.errors
          end
        end

        return true if errors.empty?

        render json: errors, status: :bad_request
        false
      end
    end
  end
end
