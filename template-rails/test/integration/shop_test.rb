require "test_helper"

class ShopTest < ActionDispatch::IntegrationTest
  setup do
    @user = sign_in
    @item = ShopItem.create!(name: "Stickers", price: 30, stock: 2)
  end

  def order(item_id: @item.id, quantity: 1, key: nil)
    headers = key ? { "Idempotency-Key" => key } : {}
    api(:post, "/api/v1/shop/orders/", body: { item_id: item_id, quantity: quantity }, headers: headers)
  end

  test "the catalogue is public and shows active items only" do
    ShopItem.create!(name: "Hidden", price: 5, is_active: false)
    api(:post, "/api/v1/auth/logout")
    get "/api/v1/shop/items/"
    assert_response :ok
    assert_equal ["Stickers"], json["results"].map { |i| i["name"] }
  end

  test "an order charges the ledger, takes stock and is audited" do
    give(@user, 100)
    order
    assert_response :created
    assert_equal 30, json["total_amount"]
    assert_equal "pending", json["state"]
    assert_equal 70, Ledger.balance_for(@user)
    assert_equal 1, @item.reload.stock
    assert AuditEvent.exists?(action: "shop.order_placed", actor_id: @user.id)

    get "/api/v1/session"
    assert_equal 70, json["user"]["balance"]
  end

  test "not enough currency is refused and charges nothing" do
    give(@user, 29)
    order
    assert_response :conflict
    assert_equal "insufficient_balance", json["code"]
    assert_equal 29, Ledger.balance_for(@user)
    assert_equal 2, @item.reload.stock
    assert_equal 0, Order.count
  end

  test "an idempotency key returns the first order instead of a second charge" do
    give(@user, 100)
    order(key: "abc-1")
    assert_response :created
    first = json["id"]
    order(key: "abc-1")
    assert_response :ok
    assert_equal first, json["id"]
    assert_equal 70, Ledger.balance_for(@user)
  end

  test "stock can't be oversold and quantity is bounded" do
    give(@user, 1000)
    order(quantity: 3)
    assert_response :conflict
    assert_equal "out_of_stock", json["code"]
    order(quantity: 11)
    assert_response :bad_request
  end

  test "a closed shop takes no orders" do
    give(@user, 100)
    with_env("ENABLE_SHOP" => "false") do
      order
      assert_response :forbidden
      assert_equal "shop_closed", json["code"]
    end
  end

  test "buyers can't cancel, fulfil or refund; another admin can" do
    give(@user, 100)
    order
    id = json["id"]
    api(:post, "/api/v1/shop/orders/#{id}/refund/")
    assert_response :forbidden

    admin = create_user(role: "admin")
    sign_in(admin)
    api(:post, "/api/v1/shop/orders/#{id}/fulfill/", body: { method: "physical", physical_from: "hq" })
    assert_response :ok
    assert_equal "physical_hq", json["fulfillment_method"]

    api(:post, "/api/v1/shop/orders/#{id}/refund/")
    assert_response :ok
    assert_equal "refunded", json["state"]
    assert_equal 100, Ledger.balance_for(@user)
    assert_equal 2, @item.reload.stock
    assert AuditEvent.exists?(action: "shop.order_refunded", actor_id: admin.id)

    api(:post, "/api/v1/shop/orders/#{id}/refund/")
    assert_response :conflict
    assert_equal 100, Ledger.balance_for(@user), "refunds happen once"
  end

  test "an admin can't move money on their own order" do
    admin = create_user(role: "admin")
    sign_in(admin)
    give(admin, 100)
    order
    api(:post, "/api/v1/shop/orders/#{json['id']}/cancel/")
    assert_response :forbidden
    assert_equal "own_order", json["code"]
  end

  test "orders are rate limited per account" do
    give(@user, 10_000)
    @item.update!(stock: 100, price: 1)
    30.times { order }
    assert_response :created
    order
    assert_response :too_many_requests
  end
end
