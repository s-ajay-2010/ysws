module Api
  module V1
    # The public catalogue: active items only. Buying needs sign-in.
    class ShopItemsController < ApplicationController
      def index
        render json: paginate(ShopItem.where(is_active: true), &:as_api_json)
      end

      def show
        render json: ShopItem.where(is_active: true).find(params[:id]).as_api_json
      end
    end
  end
end
