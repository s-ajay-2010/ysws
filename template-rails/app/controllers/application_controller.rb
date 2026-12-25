# Base for every API endpoint.
#
# Auth is a Rails session cookie (encrypted, HttpOnly). Every request that
# changes something must carry the CSRF token from GET /api/v1/session, in
# X-CSRF-Token or, like the Django backend, X-CSRFToken. Errors are JSON:
# {"detail": "...", "code": "..."}.
class ApplicationController < ActionController::API
  include ActionController::RequestForgeryProtection

  protect_from_forgery with: :exception
  wrap_parameters false

  rescue_from ActionController::InvalidAuthenticityToken do
    render json: { detail: "CSRF check failed. Reload the page and try again.", code: "csrf_failed" }, status: :forbidden
  end
  rescue_from ServiceError do |e|
    render json: e.body, status: e.status
  end
  rescue_from ActiveRecord::RecordNotFound do
    render json: { detail: "Not found.", code: "not_found" }, status: :not_found
  end
  rescue_from ActionDispatch::Http::Parameters::ParseError do
    render json: { detail: "The request body isn't valid JSON.", code: "parse_error" }, status: :bad_request
  end

  PAGE_SIZE = 25
  MAX_PAGE_SIZE = 100

  private

  # The starter site and the Django backend send the token as X-CSRFToken.
  def request_authenticity_tokens
    super + [request.headers["X-CSRFToken"]]
  end

  def current_user
    return @current_user if defined?(@current_user)

    user = session[:user_id] && User.find_by(id: session[:user_id])
    @current_user = user&.can_access? ? user : nil
  end

  def require_user!
    return if current_user

    render json: { detail: "Authentication credentials were not provided.", code: "not_authenticated" },
           status: :forbidden
  end

  def require_admin!
    return if performed?
    return if current_user&.admin?

    render json: { detail: "Admins only.", code: "permission_denied" }, status: :forbidden
  end

  # The JSON body as a plain Hash with its original value types.
  def body
    @body ||= begin
      data = request.request_parameters
      data.is_a?(Hash) ? data.to_h.deep_stringify_keys : {}
    end
  end

  def render_error(code, detail, status, extra = {})
    render json: { detail: detail, code: code }.merge(extra), status: status
  end

  # Keyset pagination ({next, previous, results}), newest first, stable under
  # concurrent writes like the Django backend's cursor pagination.
  def paginate(scope)
    size = params[:page_size].to_i
    size = PAGE_SIZE unless size.between?(1, MAX_PAGE_SIZE)
    cursor = params[:cursor].to_s
    scope = scope.where("#{scope.table_name}.id < ?", cursor.to_i) if cursor.match?(/\A\d+\z/)
    rows = scope.reorder(id: :desc).limit(size + 1).to_a
    more = rows.size > size
    rows = rows.first(size)
    query = request.query_parameters.merge("cursor" => rows.last&.id).to_query
    next_url = more ? "#{request.base_url}#{request.path}?#{query}" : nil
    { next: next_url, previous: nil, results: rows.map { |r| yield r } }
  end

  # One-shot notices for the next GET /session (redirect flows use them).
  def flash_message(level, text)
    session[:messages] = Array(session[:messages]) + [{ "level" => level, "text" => text }]
  end

  # Same-host paths only, so a ?next= can't become an open redirect.
  def safe_next(candidate)
    candidate = candidate.to_s.strip
    return nil if candidate.empty? || candidate.start_with?("//") || candidate.include?("\\")

    uri = URI(candidate)
    return candidate if uri.host.nil? && uri.scheme.nil? && candidate.start_with?("/")
    return candidate if uri.host == request.host && uri.scheme == request.scheme

    nil
  rescue URI::InvalidURIError
    nil
  end

  def rate_limited
    render json: { detail: "Too many requests. Try again later.", code: "throttled" }, status: :too_many_requests
  end
end
