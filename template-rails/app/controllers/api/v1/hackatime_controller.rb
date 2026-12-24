module Api
  module V1
    # Linking Hackatime (OAuth + PKCE). One Hackatime identity backs one
    # account; disconnecting drops the token but keeps the identity claimed.
    class HackatimeController < ApplicationController
      before_action :require_user!, except: %i[connect callback]
      before_action :require_signed_in_redirect_flow, only: %i[connect callback]

      rate_limit to: 20, within: 1.hour, only: :connect, by: -> { request.remote_ip }, with: -> { rate_limited }, name: "hackatime_connect"
      rate_limit to: 60, within: 1.hour, only: :callback, by: -> { request.remote_ip }, with: -> { rate_limited }, name: "hackatime_callback"
      rate_limit to: 60, within: 1.hour, only: :projects, by: -> { current_user&.id || request.remote_ip }, with: -> { rate_limited }, name: "hackatime_sync"

      def connect
        next_path = safe_next(params[:next])
        url = Hackatime.start_connection(session)
        session[:hackatime_next] = next_path
        redirect_to url, allow_other_host: true
      rescue Hackatime::Error => e
        return render_error(e.code, e.message, :service_unavailable) unless next_path

        flash_message("error", e.message)
        redirect_to next_path
      end

      def callback
        return fail_link("oauth_error", "Hackatime denied the connection.") if params[:error].present?
        return fail_link("bad_request", "Missing code or state.") if params[:code].blank? || params[:state].blank?

        Hackatime.complete_connection(user: current_user, code: params[:code].to_s, state: params[:state].to_s,
                                      session: session, request: request)
        next_path = safe_next(session.delete(:hackatime_next))
        if next_path
          flash_message("success", "Hackatime is connected.")
          redirect_to next_path
        else
          redirect_to Ysws::Conf.post_login_redirect, allow_other_host: true
        end
      rescue Hackatime::StateMismatch
        fail_link("state_mismatch", "This connection attempt expired.")
      rescue Hackatime::IdentityInUse
        fail_link("identity_in_use", "That Hackatime account is already connected to another account.")
      rescue Hackatime::Error => e
        Rails.logger.warn("hackatime link failed: #{e.code}")
        fail_link("connection_failed", "Hackatime connection failed.")
      end

      def account
        account = HackatimeAccount.find_by!(user_id: current_user.id)
        render json: account.as_api_json
      end

      def disconnect
        Hackatime.disconnect(user: current_user, request: request)
        head :no_content
      end

      # The signed-in user's Hackatime projects, most time first.
      def projects
        list = Hackatime.list_projects(user: current_user)
        render json: list.map { |p| { name: p.name, total_seconds: p.total_seconds } }
      rescue Hackatime::NotLinked
        render_error("hackatime_not_linked", "Connect Hackatime first.", :conflict)
      rescue Hackatime::Error => e
        Rails.logger.warn("hackatime project list failed: #{e.code}")
        render_error("hackatime_unavailable", "Hackatime isn't answering right now.", :service_unavailable)
      end

      private

      def require_signed_in_redirect_flow
        render_error("unauthenticated", "Sign in first.", :unauthorized) unless current_user
      end

      def fail_link(code, message)
        AuditEvent.try_record(AuditEvent::HACKATIME_CONNECTION_FAILED, actor: current_user, request: request,
                                                                      metadata: { reason: code })
        next_path = safe_next(session.delete(:hackatime_next))
        if next_path
          flash_message("error", message)
          return redirect_to(next_path)
        end
        render_error(code, message, :bad_request)
      end
    end
  end
end
