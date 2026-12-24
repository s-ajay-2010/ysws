# The whole schema of the Rails backend, in one step.
#
# Table and column names follow the Django backend's models so the two stay
# easy to compare, and constraints that guard money live in the database:
# one ship credit per project, unique ledger idempotency keys, one order per
# (user, idempotency key), one Hackatime identity per account and one
# delivery row per Ari webhook.
class CreateCore < ActiveRecord::Migration[8.1]
  def change
    create_table :users do |t|
      t.string :hca_id, null: false, limit: 191
      t.string :email
      t.string :display_name, null: false, default: "", limit: 150
      t.string :slack_id, limit: 64
      t.string :address_street, null: false, default: ""
      t.string :address_city, null: false, default: ""
      t.string :address_region, null: false, default: ""
      t.string :address_postal_code, null: false, default: ""
      t.string :address_country, null: false, default: ""
      t.string :role, null: false, default: "user", limit: 16
      t.boolean :is_reviewer, null: false, default: false
      t.string :verification_status, null: false, default: "", limit: 32
      t.boolean :is_eligible, null: false, default: false
      t.boolean :is_banned, null: false, default: false
      t.string :banned_reason, null: false, default: "", limit: 300
      t.boolean :is_active, null: false, default: true
      t.datetime :last_login_at
      t.timestamps
    end
    add_index :users, :hca_id, unique: true
    add_index :users, :email, unique: true
    add_index :users, :slack_id, unique: true
    add_index :users, :role
    add_check_constraint :users, "role IN ('user', 'admin')", name: "users_role_valid"

    create_table :projects do |t|
      t.references :user, null: false, foreign_key: { on_delete: :cascade }
      t.string :name, null: false, limit: 120
      t.text :description, null: false, default: ""
      t.string :repo_url, null: false, default: "", limit: 500
      t.string :demo_url, null: false, default: "", limit: 500
      t.jsonb :extra, null: false, default: {}
      t.string :state, null: false, default: "draft", limit: 32
      t.string :check_status, null: false, default: "inconclusive", limit: 16
      t.jsonb :check_reasons, null: false, default: []
      t.float :language_ratio
      t.integer :total_seconds
      t.integer :source_files
      t.integer :total_files
      t.datetime :last_checked_at
      t.text :reviewer_notes, null: false, default: ""
      t.timestamps
    end
    add_index :projects, :state
    add_index :projects, [:user_id, :state]

    # A Hackatime project counts towards at most one of its owner's projects,
    # so the same hours can never be shipped twice.
    create_table :hackatime_links do |t|
      t.references :project, null: false, foreign_key: { on_delete: :cascade }
      t.references :user, null: false, foreign_key: { on_delete: :cascade }
      t.string :name, null: false, limit: 200
      t.timestamps
    end
    add_index :hackatime_links, [:user_id, :name], unique: true, name: "hackatime_project_linked_once"

    create_table :hackatime_accounts do |t|
      t.references :user, null: false, foreign_key: { on_delete: :cascade }, index: { unique: true }
      t.string :hackatime_user_id, null: false, default: "", limit: 64
      t.text :access_token # Active Record Encryption
      t.string :scopes, null: false, default: "", limit: 256
      t.string :github_username, null: false, default: "", limit: 128
      t.string :slack_id, null: false, default: "", limit: 64
      t.string :trust_level, null: false, default: "", limit: 32
      t.timestamps
    end
    add_index :hackatime_accounts, :hackatime_user_id, unique: true,
      where: "hackatime_user_id <> ''", name: "hackatime_identity_linked_once"

    create_table :reviews do |t|
      t.references :project, null: false, foreign_key: { on_delete: :cascade }, index: { unique: true }
      t.string :ari_id, null: false, default: "", limit: 64
      t.string :status, null: false, default: "pending", limit: 16
      t.integer :version, null: false, default: 1
      t.string :last_event, null: false, default: "", limit: 64
      t.integer :approved_seconds
      t.datetime :submitted_at
      t.datetime :decided_at
      t.timestamps
    end

    create_table :ari_deliveries do |t|
      t.string :delivery_id, null: false, limit: 128
      t.string :event, null: false, default: "", limit: 64
      t.string :external_id, null: false, default: "", limit: 64
      t.datetime :created_at, null: false
    end
    add_index :ari_deliveries, :delivery_id, unique: true

    create_table :ledger_entries do |t|
      t.references :user, null: false, foreign_key: { on_delete: :cascade }
      # RESTRICT: a paid project can't disappear while its credit stays.
      t.references :project, foreign_key: { on_delete: :restrict }
      t.string :kind, null: false, limit: 16
      t.integer :seconds, null: false, default: 0
      t.integer :amount, null: false
      t.string :reason, null: false, default: "", limit: 200
      t.decimal :multiplier, precision: 8, scale: 4, null: false, default: 1
      t.jsonb :details, null: false, default: {}
      t.string :idempotency_key, limit: 64
      t.datetime :created_at, null: false
    end
    add_index :ledger_entries, :idempotency_key, unique: true
    add_index :ledger_entries, [:project_id, :kind], unique: true, name: "ledger_one_credit_per_ship"
    add_index :ledger_entries, :created_at
    add_check_constraint :ledger_entries, "amount <> 0", name: "ledger_amount_nonzero"

    create_table :shop_items do |t|
      t.string :name, null: false, limit: 120
      t.text :description, null: false, default: ""
      t.integer :price, null: false
      t.decimal :hours_equivalent, precision: 8, scale: 2, null: false, default: 0
      t.integer :stock, null: false, default: 0
      t.string :image, null: false, default: "", limit: 500
      t.boolean :is_active, null: false, default: true
      t.timestamps
    end
    add_check_constraint :shop_items, "price >= 1", name: "shop_item_price_ok"
    add_check_constraint :shop_items, "stock >= 0", name: "shop_item_stock_ok"

    create_table :orders do |t|
      t.references :user, null: false, foreign_key: { on_delete: :restrict }
      t.references :item, null: false, foreign_key: { to_table: :shop_items, on_delete: :restrict }
      t.integer :quantity, null: false
      t.integer :unit_price, null: false
      t.integer :total_amount, null: false
      t.string :state, null: false, default: "pending", limit: 16
      t.string :idempotency_key, null: false, default: "", limit: 64
      t.integer :refunded_amount, null: false, default: 0
      t.datetime :placed_at, null: false
      t.datetime :fulfilled_at
      t.string :fulfillment_method, null: false, default: "", limit: 16
      t.references :fulfilled_by, foreign_key: { to_table: :users, on_delete: :nullify }
      t.string :fulfilled_by_name, null: false, default: "", limit: 150
      t.datetime :cancelled_at
      t.datetime :closed_at
      t.timestamps
    end
    add_index :orders, [:user_id, :state]
    add_index :orders, [:user_id, :idempotency_key], unique: true,
      where: "idempotency_key <> ''", name: "shop_one_order_per_idempotency_key"
    add_check_constraint :orders, "quantity >= 1", name: "shop_order_quantity_ok"

    create_table :audit_events do |t|
      t.string :action, null: false, limit: 64
      t.string :source, null: false, default: "web", limit: 16
      t.references :actor, foreign_key: { to_table: :users, on_delete: :nullify }
      t.string :actor_role, null: false, default: "", limit: 16
      t.string :target_type, null: false, default: "", limit: 64
      t.string :target_id, null: false, default: "", limit: 64
      t.string :request_id, null: false, default: "", limit: 64
      t.inet :ip_address
      t.string :user_agent, null: false, default: "", limit: 256
      t.jsonb :metadata, null: false, default: {}
      t.datetime :created_at, null: false
    end
    add_index :audit_events, [:target_type, :target_id]
    add_index :audit_events, [:action, :created_at]
  end
end
