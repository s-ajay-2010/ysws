# A request that cannot proceed, with a client-safe code and message.
# Controllers render it as {"detail", "code"[, "fields"]} with `status`.
class ServiceError < StandardError
  attr_reader :code, :status, :fields

  def initialize(code, message, status: 409, fields: [])
    super(message)
    @code = code
    @status = status
    @fields = fields
  end

  def body
    out = { detail: message, code: code }
    out[:fields] = fields if fields.any?
    out
  end
end
