module Api
  module V1
    # Ari's decision webhook. It authenticates the sender with an HMAC
    # signature instead of a session, so CSRF doesn't apply here and the
    # session is never read. Ari retries anything but a 2xx.
    class WebhooksController < ApplicationController
      MAX_BODY_BYTES = 256 * 1024

      skip_forgery_protection

      def ari
        return render_error("not_configured", "Ari webhooks are not configured.", :service_unavailable) if Ysws::Conf.ari_webhook_secret.empty?

        raw = request.raw_post.to_s
        return render_error("too_large", "Payload is too large.", :content_too_large) if raw.bytesize > MAX_BODY_BYTES

        delivery_id = request.headers[Ari::DELIVERY_HEADER].to_s
        verified = Ari.verify_delivery(raw_body: raw, timestamp: request.headers[Ari::TIMESTAMP_HEADER],
                                       delivery_id: delivery_id, signature: request.headers[Ari::SIGNATURE_HEADER])
        unless verified
          Rails.logger.warn("ari webhook rejected: bad signature")
          return render_error("invalid_signature", "Invalid signature.", :unauthorized)
        end

        payload = begin
          JSON.parse(raw)
        rescue JSON::ParserError
          return render_error("invalid_json", "Invalid JSON.", :bad_request)
        end
        unless payload.is_a?(Hash) && payload["event"].present? && payload["external_id"].present?
          return render_error("invalid_payload", "Missing event or external_id.", :unprocessable_content)
        end

        result = Ships.apply_ari_event(payload, delivery_id: delivery_id)
        render json: { ok: true, handled: result.handled, duplicate: result.duplicate }
      end
    end
  end
end
