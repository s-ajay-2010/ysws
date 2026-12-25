# This file is auto-generated from the current state of the database. Instead
# of editing this file, please use the migrations feature of Active Record to
# incrementally modify your database, and then regenerate this schema definition.
#
# This file is the source Rails uses to define your schema when running `bin/rails
# db:schema:load`. When creating a new database, `bin/rails db:schema:load` tends to
# be faster and is potentially less error prone than running all of your
# migrations from scratch. Old migrations may fail to apply correctly if those
# migrations use external dependencies or application code.
#
# It's strongly recommended that you check this file into your version control system.

ActiveRecord::Schema[8.1].define(version: 2026_12_24_000001) do
  # These are extensions that must be enabled in order to support this database
  enable_extension "pg_catalog.plpgsql"

  create_table "ari_deliveries", force: :cascade do |t|
    t.string "delivery_id", limit: 128, null: false
    t.string "event", limit: 64, default: "", null: false
    t.string "external_id", limit: 64, default: "", null: false
    t.datetime "created_at", null: false
    t.index ["delivery_id"], name: "index_ari_deliveries_on_delivery_id", unique: true
  end

  create_table "audit_events", force: :cascade do |t|
    t.string "action", limit: 64, null: false
    t.string "source", limit: 16, default: "web", null: false
    t.bigint "actor_id"
    t.string "actor_role", limit: 16, default: "", null: false
    t.string "target_type", limit: 64, default: "", null: false
    t.string "target_id", limit: 64, default: "", null: false
    t.string "request_id", limit: 64, default: "", null: false
    t.inet "ip_address"
    t.string "user_agent", limit: 256, default: "", null: false
    t.jsonb "metadata", default: {}, null: false
    t.datetime "created_at", null: false
    t.index ["action", "created_at"], name: "index_audit_events_on_action_and_created_at"
    t.index ["actor_id"], name: "index_audit_events_on_actor_id"
    t.index ["target_type", "target_id"], name: "index_audit_events_on_target_type_and_target_id"
  end

  create_table "hackatime_accounts", force: :cascade do |t|
    t.bigint "user_id", null: false
    t.string "hackatime_user_id", limit: 64, default: "", null: false
    t.text "access_token"
    t.string "scopes", limit: 256, default: "", null: false
    t.string "github_username", limit: 128, default: "", null: false
    t.string "slack_id", limit: 64, default: "", null: false
    t.string "trust_level", limit: 32, default: "", null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["hackatime_user_id"], name: "hackatime_identity_linked_once", unique: true, where: "((hackatime_user_id)::text <> ''::text)"
    t.index ["user_id"], name: "index_hackatime_accounts_on_user_id", unique: true
  end

  create_table "hackatime_links", force: :cascade do |t|
    t.bigint "project_id", null: false
    t.bigint "user_id", null: false
    t.string "name", limit: 200, null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["project_id"], name: "index_hackatime_links_on_project_id"
    t.index ["user_id", "name"], name: "hackatime_project_linked_once", unique: true
    t.index ["user_id"], name: "index_hackatime_links_on_user_id"
  end

  create_table "ledger_entries", force: :cascade do |t|
    t.bigint "user_id", null: false
    t.bigint "project_id"
    t.string "kind", limit: 16, null: false
    t.integer "seconds", default: 0, null: false
    t.integer "amount", null: false
    t.string "reason", limit: 200, default: "", null: false
    t.decimal "multiplier", precision: 8, scale: 4, default: "1.0", null: false
    t.jsonb "details", default: {}, null: false
    t.string "idempotency_key", limit: 64
    t.datetime "created_at", null: false
    t.index ["created_at"], name: "index_ledger_entries_on_created_at"
    t.index ["idempotency_key"], name: "index_ledger_entries_on_idempotency_key", unique: true
    t.index ["project_id", "kind"], name: "ledger_one_credit_per_ship", unique: true
    t.index ["project_id"], name: "index_ledger_entries_on_project_id"
    t.index ["user_id"], name: "index_ledger_entries_on_user_id"
    t.check_constraint "amount <> 0", name: "ledger_amount_nonzero"
  end

  create_table "orders", force: :cascade do |t|
    t.bigint "user_id", null: false
    t.bigint "item_id", null: false
    t.integer "quantity", null: false
    t.integer "unit_price", null: false
    t.integer "total_amount", null: false
    t.string "state", limit: 16, default: "pending", null: false
    t.string "idempotency_key", limit: 64, default: "", null: false
    t.integer "refunded_amount", default: 0, null: false
    t.datetime "placed_at", null: false
    t.datetime "fulfilled_at"
    t.string "fulfillment_method", limit: 16, default: "", null: false
    t.bigint "fulfilled_by_id"
    t.string "fulfilled_by_name", limit: 150, default: "", null: false
    t.datetime "cancelled_at"
    t.datetime "closed_at"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["fulfilled_by_id"], name: "index_orders_on_fulfilled_by_id"
    t.index ["item_id"], name: "index_orders_on_item_id"
    t.index ["user_id", "idempotency_key"], name: "shop_one_order_per_idempotency_key", unique: true, where: "((idempotency_key)::text <> ''::text)"
    t.index ["user_id", "state"], name: "index_orders_on_user_id_and_state"
    t.index ["user_id"], name: "index_orders_on_user_id"
    t.check_constraint "quantity >= 1", name: "shop_order_quantity_ok"
  end

  create_table "projects", force: :cascade do |t|
    t.bigint "user_id", null: false
    t.string "name", limit: 120, null: false
    t.text "description", default: "", null: false
    t.string "repo_url", limit: 500, default: "", null: false
    t.string "demo_url", limit: 500, default: "", null: false
    t.jsonb "extra", default: {}, null: false
    t.string "state", limit: 32, default: "draft", null: false
    t.string "check_status", limit: 16, default: "inconclusive", null: false
    t.jsonb "check_reasons", default: [], null: false
    t.float "language_ratio"
    t.integer "total_seconds"
    t.integer "source_files"
    t.integer "total_files"
    t.datetime "last_checked_at"
    t.text "reviewer_notes", default: "", null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["state"], name: "index_projects_on_state"
    t.index ["user_id", "state"], name: "index_projects_on_user_id_and_state"
    t.index ["user_id"], name: "index_projects_on_user_id"
  end

  create_table "reviews", force: :cascade do |t|
    t.bigint "project_id", null: false
    t.string "ari_id", limit: 64, default: "", null: false
    t.string "status", limit: 16, default: "pending", null: false
    t.integer "version", default: 1, null: false
    t.string "last_event", limit: 64, default: "", null: false
    t.integer "approved_seconds"
    t.datetime "submitted_at"
    t.datetime "decided_at"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["project_id"], name: "index_reviews_on_project_id", unique: true
  end

  create_table "shop_items", force: :cascade do |t|
    t.string "name", limit: 120, null: false
    t.text "description", default: "", null: false
    t.integer "price", null: false
    t.decimal "hours_equivalent", precision: 8, scale: 2, default: "0.0", null: false
    t.integer "stock", default: 0, null: false
    t.string "image", limit: 500, default: "", null: false
    t.boolean "is_active", default: true, null: false
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.check_constraint "price >= 1", name: "shop_item_price_ok"
    t.check_constraint "stock >= 0", name: "shop_item_stock_ok"
  end

  create_table "users", force: :cascade do |t|
    t.string "hca_id", limit: 191, null: false
    t.string "email"
    t.string "display_name", limit: 150, default: "", null: false
    t.string "slack_id", limit: 64
    t.string "address_street", default: "", null: false
    t.string "address_city", default: "", null: false
    t.string "address_region", default: "", null: false
    t.string "address_postal_code", default: "", null: false
    t.string "address_country", default: "", null: false
    t.string "role", limit: 16, default: "user", null: false
    t.boolean "is_reviewer", default: false, null: false
    t.string "verification_status", limit: 32, default: "", null: false
    t.boolean "is_eligible", default: false, null: false
    t.boolean "is_banned", default: false, null: false
    t.string "banned_reason", limit: 300, default: "", null: false
    t.boolean "is_active", default: true, null: false
    t.datetime "last_login_at"
    t.datetime "created_at", null: false
    t.datetime "updated_at", null: false
    t.index ["email"], name: "index_users_on_email", unique: true
    t.index ["hca_id"], name: "index_users_on_hca_id", unique: true
    t.index ["role"], name: "index_users_on_role"
    t.index ["slack_id"], name: "index_users_on_slack_id", unique: true
    t.check_constraint "role::text = ANY (ARRAY['user'::character varying, 'admin'::character varying]::text[])", name: "users_role_valid"
  end

  add_foreign_key "audit_events", "users", column: "actor_id", on_delete: :nullify
  add_foreign_key "hackatime_accounts", "users", on_delete: :cascade
  add_foreign_key "hackatime_links", "projects", on_delete: :cascade
  add_foreign_key "hackatime_links", "users", on_delete: :cascade
  add_foreign_key "ledger_entries", "projects", on_delete: :restrict
  add_foreign_key "ledger_entries", "users", on_delete: :cascade
  add_foreign_key "orders", "shop_items", column: "item_id", on_delete: :restrict
  add_foreign_key "orders", "users", column: "fulfilled_by_id", on_delete: :nullify
  add_foreign_key "orders", "users", on_delete: :restrict
  add_foreign_key "projects", "users", on_delete: :cascade
  add_foreign_key "reviews", "projects", on_delete: :cascade
end
