# Ari review platform: one HMAC-signed JSON body per project to
# {ARI_API_BASE}/api/ingest/{ARI_PROGRAM_ID}, and HMAC-signed decision
# webhooks back. Mirrors apps/reviews/ari.py.
module Ari
  SIGNATURE_HEADER = "X-Ari-Signature".freeze
  TIMESTAMP_HEADER = "X-Ari-Timestamp".freeze
  DELIVERY_HEADER = "X-Ari-Delivery-Id".freeze

  class Error < StandardError
    attr_reader :code, :status

    def initialize(code, message, status = nil)
      super(message)
      @code = code
      @status = status
    end
  end

  module_function

  def conf = Ysws::Conf

  def sign(body, secret) = OpenSSL::HMAC.hexdigest("SHA256", secret, body)

  # Deterministic JSON (sorted keys, no spaces), like json.dumps(sort_keys=True).
  def canonical_json(value)
    case value
    when Hash then "{#{value.sort_by { |k, _| k.to_s }.map { |k, v| "#{k.to_s.to_json}:#{canonical_json(v)}" }.join(',')}}"
    when Array then "[#{value.map { |v| canonical_json(v) }.join(',')}]"
    else value.to_json
    end
  end

  def submit_ship(payload)
    secret = conf.ari_signing_secret
    raise Error.new("not_configured", "Ari review is not configured.", 503) if conf.ari_program_id.empty? || secret.empty?

    body = canonical_json(payload)
    url = "#{conf.ari_api_base}/api/ingest/#{ERB::Util.url_encode(conf.ari_program_id)}"
    res = HttpJson.post_raw(url, body, headers: { "Content-Type" => "application/json", SIGNATURE_HEADER => sign(body, secret) },
                                       timeout: conf.ari_timeout)
    raise Error.new("rejected", "Ari rejected the submission.", res.status) if res.status >= 400
    raise Error.new("invalid_response", "Ari returned invalid JSON.") unless res.body.is_a?(Hash)

    ari_id = res.body["id"].to_s
    raise Error.new("invalid_response", "Ari returned no submission id.") if ari_id.empty?

    ari_id
  rescue HttpJson::Error
    raise Error.new("unavailable", "Ari is unreachable.")
  end

  # True when a webhook is fresh and signed with ARI_WEBHOOK_SECRET. The signed
  # bytes are "timestamp.delivery_id.raw_body", so a captured delivery can't be
  # replayed with a new timestamp or against another event.
  def verify_delivery(raw_body:, timestamp:, delivery_id:, signature:)
    secret = conf.ari_webhook_secret
    return false if secret.empty? || delivery_id.to_s.empty? || signature.to_s.empty?

    sent_at = Integer(timestamp.to_s, 10, exception: false)
    return false if sent_at.nil? || (Time.now.to_i - sent_at).abs > conf.ari_webhook_tolerance

    expected = sign("#{timestamp}.#{delivery_id}.#{raw_body}", secret)
    ActiveSupport::SecurityUtils.secure_compare(expected, signature.to_s.strip.downcase)
  end
end
