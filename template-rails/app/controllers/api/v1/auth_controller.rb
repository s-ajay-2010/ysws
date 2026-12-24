module Api
  module V1
    # Sign-in with Hack Club Auth (OIDC authorization code + PKCE + nonce).
    # The state, nonce and verifier live in the session for one attempt only.
    class AuthController < ApplicationController
      rate_limit to: 20, within: 1.hour, only: :login, by: -> { request.remote_ip }, with: -> { rate_limited }, name: "auth_login"
      rate_limit to: 60, within: 1.hour, only: :callback, by: -> { request.remote_ip }, with: -> { rate_limited }, name: "auth_callback"
      rate_limit to: 60, within: 1.hour, only: :logout, by: -> { request.remote_ip }, with: -> { rate_limited }, name: "auth_logout"

      def login
        next_path = safe_next(params[:next]) || Ysws::Conf.post_login_redirect
        verifier, challenge = HackClubAuth.pkce_pair
        state = HackClubAuth.random_token
        nonce = HackClubAuth.random_token
        url = HackClubAuth.authorization_url(state: state, nonce: nonce, code_challenge: challenge)
        session[:auth] = { "state" => state, "nonce" => nonce, "verifier" => verifier,
                           "next" => next_path, "started_at" => Time.now.to_i }
        redirect_to url, allow_other_host: true
      rescue HackClubAuth::Error => e
        fail_login(e.code, e.message, e.code == "provider_unavailable" ? 503 : 500)
      end

      def callback
        attempt = session.delete(:auth) || {}
        return fail_login("provider_error", "Hack Club Auth refused the sign-in. Please try again.", 400) if params[:error].present?

        expected = attempt["state"].to_s
        state = params[:state].to_s
        if expected.empty? || state.empty? || !ActiveSupport::SecurityUtils.secure_compare(expected, state)
          return fail_login("invalid_state", "This sign-in link is invalid or has expired. Please start again.", 400)
        end
        if Time.now.to_i - attempt["started_at"].to_i > Ysws::Conf.auth_state_ttl
          return fail_login("state_expired", "This sign-in took too long. Please start again.", 400)
        end
        return fail_login("missing_code", "Hack Club Auth did not return a code.", 400) if params[:code].blank?

        claims = HackClubAuth.authenticate_code(code: params[:code].to_s, code_verifier: attempt["verifier"].to_s,
                                                nonce: attempt["nonce"].to_s)
        if !Ysws::Conf.allow_signups? && !User.exists?(hca_id: claims["sub"])
          AuditEvent.try_record(AuditEvent::AUTH_SIGNUP_BLOCKED, request: request, metadata: { reason: "signups_closed" })
          return render_error("signup_disabled", "Sign-ups are closed right now. Existing accounts can still sign in.", 403)
        end

        user, created = begin
          Accounts.sync_from_claims(claims, request: request)
        rescue ActiveRecord::RecordNotUnique
          # Two tabs racing the very first sign-in.
          [User.find_by!(hca_id: claims["sub"]), false]
        end
        return fail_login("account_disabled", "This account has been disabled.", 403) unless user.is_active
        return fail_login("account_banned", "This account has been banned.", 403) if user.is_banned

        # A fresh session: a session id from before sign-in is never reused.
        reset_session
        session[:user_id] = user.id
        session[:auth_at] = Time.now.to_i
        user.update_column(:last_login_at, Time.current)
        AuditEvent.record!(AuditEvent::AUTH_LOGIN_SUCCEEDED, actor: user, request: request, metadata: { new_account: created })
        # A same-host ?next=, else AUTH_POST_LOGIN_REDIRECT (organizer config, may be another host).
        target = safe_next(attempt["next"])
        target ? redirect_to(target) : redirect_to(Ysws::Conf.post_login_redirect, allow_other_host: true)
      rescue HackClubAuth::Error => e
        fail_login(e.code, e.message, e.code == "provider_unavailable" ? 503 : 400)
      end

      def logout
        AuditEvent.record!(AuditEvent::AUTH_LOGOUT, actor: current_user, request: request) if current_user
        reset_session
        head :no_content
      end

      private

      def fail_login(code, message, status)
        AuditEvent.try_record(AuditEvent::AUTH_LOGIN_FAILED, request: request, metadata: { reason: code })
        render_error(code, message, status)
      end
    end
  end
end
