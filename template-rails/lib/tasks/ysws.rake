namespace :ysws do
  desc "Print a new FIELD_ENCRYPTION_KEYS value"
  task :generate_key do
    require "securerandom"
    puts SecureRandom.alphanumeric(48)
  end

  desc "Make an existing user an admin: bin/rails ysws:promote_admin[email-or-hca-id]"
  task :promote_admin, [:who] => :environment do |_t, args|
    who = args[:who].to_s.strip
    user = User.find_by(email: who.downcase) || User.find_by(hca_id: who)
    abort "No user with that email or Hack Club ID. Sign in once first." unless user
    Roles.set_role!(actor: nil, target: user, role: "admin", reason: "promote_admin task", source: "system")
    puts "#{user.display_name.presence || user.email} is now an admin."
  end

  desc "Validate ysws.json and print what it sets"
  task check_spec: :environment do
    spec = Ysws.spec
    puts "reviews: #{spec.reviews.mode}, shop: #{spec.modules.shop}, ship fields: #{spec.ship_fields.size}, " \
         "payout blocks: #{spec.payout_blocks.map(&:type).join(' > ')}"
  end
end
