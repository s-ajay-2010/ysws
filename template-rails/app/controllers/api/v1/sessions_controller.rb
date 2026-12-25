module Api
  module V1
    # GET /api/v1/session: everything a frontend needs for its first screen
    # (program, rules, shop state, the signed-in user or null) and the CSRF
    # token. The session cookie is HttpOnly, so this is how a script gets it.
    class SessionsController < ApplicationController
      def show
        messages = Array(session.delete(:messages))
        render json: {
          program: Ysws::Conf.program,
          rules: rules,
          shop_open: Shop.open?,
          allow_signups: Ysws::Conf.allow_signups?,
          user: user_json,
          messages: messages,
          csrf_token: form_authenticity_token
        }
      end

      private

      def rules
        c = Ysws::Conf
        {
          lang_required: c.lang_required, lang_min_ratio: c.lang_min_ratio,
          lang_capped: c.lang_capped, lang_capped_max_ratio: c.lang_capped_max_ratio,
          source_extensions: c.source_extensions, min_source_files: c.min_source_files,
          min_ship_hours: c.min_ship_hours, currency_per_hour: c.currency_per_hour,
          max_hours_per_project: c.max_hours_per_project,
          require_verification: c.require_verification?,
          hackatime_start_date: c.hackatime_start_date&.iso8601,
          ship_fields: ShipFields.public_list
        }
      end

      def user_json
        user = current_user
        return nil unless user

        user.as_api_json.merge(
          balance: user.balance, avatar_url: user.avatar_url, can_review: user.can_review?,
          is_admin: user.admin?, hackatime_connected: user.hackatime_account&.token? || false
        )
      end
    end
  end
end
