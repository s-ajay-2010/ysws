require "test_helper"

# Real concurrency: no wrapping transaction, so each thread has its own
# connection and the row locks are what keeps the balance from being spent
# twice.
class ShopConcurrencyTest < ActiveSupport::TestCase
  self.use_transactional_tests = false

  teardown do
    # Append-only rows are cleared with SQL, bypassing the model guards.
    %w[audit_events orders ledger_entries shop_items users].each do |t|
      ActiveRecord::Base.connection.execute("DELETE FROM #{t}")
    end
  end

  test "two simultaneous orders can't both spend the same balance" do
    user = create_user
    give(user, 30)
    # Different items, so only the buyer's row lock serialises the orders.
    items = 4.times.map { |i| ShopItem.create!(name: "Pin #{i}", price: 30, stock: 10) }
    gate = Queue.new
    threads = items.map do |item|
      Thread.new do
        gate.pop
        ActiveRecord::Base.connection_pool.with_connection do
          Shop.create_order(user: user, item_id: item.id, quantity: 1)
          :ok
        rescue ServiceError => e
          e.code
        end
      end
    end
    4.times { gate << :go }
    results = threads.map(&:value)
    assert_equal 1, results.count(:ok), results.inspect
    assert_equal 3, results.count("insufficient_balance")
    assert_equal 0, Ledger.balance_for(user)
    assert_equal 39, items.sum { |i| i.reload.stock }
  end
end
