module Api
  module V1
    # Append-only ledger rows: your own, or anyone's for an admin (?mine=1
    # lets an admin read their own wallet).
    class LedgerController < ApplicationController
      before_action :require_user!

      def index
        render json: paginate(visible, &:as_api_json)
      end

      def show
        render json: visible.find(params[:id]).as_api_json
      end

      def balance
        render json: { balance: Ledger.balance_for(current_user) }
      end

      private

      def visible
        current_user.admin? && params[:mine] != "1" ? LedgerEntry.all : LedgerEntry.where(user_id: current_user.id)
      end
    end
  end
end
