# Production refuses to boot with a missing or weak core setting, listing
# every problem at once (the Django backend does the same).
if Rails.env.production? && !ENV["SKIP_BOOT_CHECKS"]
  problems = []
  problems << "SECRET_KEY_BASE: set a random string of at least 64 characters" if ENV["SECRET_KEY_BASE"].to_s.length < 64
  problems << "DATABASE_URL: required" if ENV["DATABASE_URL"].to_s.empty?
  if ENV["FIELD_ENCRYPTION_KEYS"].to_s.split(",").map(&:strip).reject(&:empty?).empty?
    problems << "FIELD_ENCRYPTION_KEYS: required (bin/rails ysws:generate_key prints one)"
  end
  if Ysws.spec.own_reviews?
    problems << "ysws.json reviews.mode is 'own': the Rails backend supports Ari reviews only"
  end
  raise "Configuration problems:\n  - #{problems.join("\n  - ")}" if problems.any?
end
