module Api
  module V1
    # Buyers place and read their own orders; admins see every order and
    # cancel, fulfil or refund them (never their own).
    class OrdersController < ApplicationController
      before_action :require_user!
      before_action :require_admin!, only: %i[cancel fulfill refund]

      rate_limit to: 30, within: 1.hour, only: :create, by: -> { current_user&.id || request.remote_ip },
                 with: -> { rate_limited }, name: "shop_order"

      def index
        render json: paginate(visible.includes(:item), &:as_api_json)
      end

      def show
        render json: visible.find(params[:id]).as_api_json
      end

      def create
        item_id = body["item_id"]
        quantity = body.fetch("quantity", 1)
        errors = {}
        errors["item_id"] = ["A valid integer is required."] unless item_id.is_a?(Integer) && item_id >= 1
        unless quantity.is_a?(Integer) && quantity.between?(1, Shop::MAX_QUANTITY)
          errors["quantity"] = ["Must be a whole number from 1 to #{Shop::MAX_QUANTITY}."]
        end
        return render json: errors, status: :bad_request if errors.any?

        result = Shop.create_order(user: current_user, item_id: item_id, quantity: quantity,
                                   idempotency_key: request.headers["Idempotency-Key"], request: request)
        render json: result.order.as_api_json, status: result.created ? :created : :ok
      end

      def cancel
        render json: Shop.cancel(visible.find(params[:id]).id, actor: current_user, request: request).as_api_json
      end

      def fulfill
        method = Shop.fulfillment_method(body["method"], body["physical_from"])
        order = Shop.fulfill(visible.find(params[:id]).id, actor: current_user, method: method, request: request)
        render json: order.as_api_json
      end

      def refund
        render json: Shop.refund(visible.find(params[:id]).id, actor: current_user, request: request).as_api_json
      end

      private

      def visible
        current_user.admin? ? Order.all : Order.where(user_id: current_user.id)
      end
    end
  end
end
