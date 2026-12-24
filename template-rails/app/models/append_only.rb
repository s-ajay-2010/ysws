# Rows that are facts (ledger movements, audit events) are written once and
# never changed or deleted through the application.
module AppendOnly
  extend ActiveSupport::Concern

  class ImmutableRecord < StandardError; end

  included do
    before_update { raise ImmutableRecord, "#{self.class.name} rows are append-only" }
    before_destroy { raise ImmutableRecord, "#{self.class.name} rows are append-only" }
  end

  class_methods do
    def update_all(*) = raise(ImmutableRecord, "#{name} rows are append-only")
    def delete_all(*) = raise(ImmutableRecord, "#{name} rows are append-only")
  end

  def readonly? = persisted? || super
end
