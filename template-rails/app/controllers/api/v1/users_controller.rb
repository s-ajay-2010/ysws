module Api
  module V1
    # The signed-in account, and the admin-only user list, role changes and bans.
    class UsersController < ApplicationController
      before_action :require_user!
      before_action :require_admin!, except: %i[me update_me]

      def me = render(json: current_user.as_api_json)

      # Only display_name is writable; everything else belongs to Hack Club Auth.
      def update_me
        protected_fields = body.keys - ["display_name"]
        if protected_fields.any?
          return render json: protected_fields.sort.to_h { |f| [f, ["This field is read-only."]] }, status: :bad_request
        end

        name = body["display_name"].to_s.strip
        return render json: { display_name: ["This field may not be blank."] }, status: :bad_request if name.empty?
        return render json: { display_name: ["Ensure this field has no more than 150 characters."] }, status: :bad_request if name.length > 150

        current_user.update!(display_name: name)
        AuditEvent.record!(AuditEvent::ACCOUNT_UPDATED, actor: current_user, target: current_user, request: request,
                                                       metadata: { fields: ["display_name"] })
        render json: current_user.as_api_json
      end

      def index
        scope = User.all
        if (q = params[:q].to_s.strip).present?
          like = "%#{User.sanitize_sql_like(q)}%"
          scope = scope.where("email ILIKE :q OR display_name ILIKE :q OR slack_id ILIKE :q", q: like)
        end
        render json: paginate(scope, &:as_api_json)
      end

      def show = render(json: User.find(params[:id]).as_api_json)

      def role
        user = Roles.set_role!(actor: current_user, target: User.find(params[:id]), role: body["role"].to_s,
                               reason: body["reason"].to_s[0, 300], request: request)
        render json: user.as_api_json
      end

      def ban
        user = Roles.ban!(actor: current_user, target: User.find(params[:id]), reason: body["reason"].to_s, request: request)
        render json: user.as_api_json
      end

      def unban
        user = Roles.unban!(actor: current_user, target: User.find(params[:id]), request: request)
        render json: user.as_api_json
      end
    end
  end
end
