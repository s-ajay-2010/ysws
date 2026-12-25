# Something a participant can buy with currency.
class ShopItem < ApplicationRecord
  has_many :orders, foreign_key: :item_id, dependent: :restrict_with_exception
  validates :name, presence: true
  validates :price, numericality: { only_integer: true, greater_than_or_equal_to: 1 }
  validates :stock, numericality: { only_integer: true, greater_than_or_equal_to: 0 }

  def as_api_json
    {
      id: id, name: name, description: description, price: price,
      hours_equivalent: hours_equivalent.to_s, stock: stock, image: image.presence,
      is_active: is_active, created_at: created_at
    }
  end
end
