# The starter participant site the YSWS builder writes to site/: index.html
# for every /app/ route (the site routes on the client) and its files under
# /static/site/.
class SiteController < ActionController::Base
  # Static files only, no session state: the cross-origin <script> guard
  # would refuse app.js.
  skip_forgery_protection
  SITE = Rails.root.join("site")
  TYPES = { ".js" => "text/javascript", ".css" => "text/css", ".svg" => "image/svg+xml",
            ".png" => "image/png", ".jpg" => "image/jpeg", ".webp" => "image/webp", ".ico" => "image/x-icon" }.freeze

  def index
    file = SITE.join("index.html")
    unless file.file?
      return render plain: "No site/ folder: this backend serves only the API under /api/v1.", status: :not_found
    end

    response.headers["Cache-Control"] = "no-cache"
    render html: file.read.html_safe
  end

  def asset
    name = params[:file].to_s
    path = SITE.join(name)
    type = TYPES[File.extname(name).downcase]
    return head(:not_found) unless type && path.file? && path.dirname == SITE

    send_file path, type: type, disposition: "inline"
  end
end
