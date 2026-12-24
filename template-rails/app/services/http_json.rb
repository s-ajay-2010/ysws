require "net/http"

# A small JSON-over-HTTPS client for the providers the backend talks to
# (Hack Club Auth, Hackatime, GitHub, Ari). Never logs bodies: they can carry
# codes and tokens. Redirects are not followed.
module HttpJson
  class Error < StandardError
    attr_reader :code, :status

    def initialize(code, status = nil)
      super(code)
      @code = code
      @status = status
    end
  end

  Response = Data.define(:status, :body, :raw)

  module_function

  def get(url, headers: {}, params: nil, timeout: 8)
    uri = URI(url)
    uri.query = URI.encode_www_form(params) if params && !params.empty?
    request(Net::HTTP::Get.new(uri), uri, headers, timeout)
  end

  def post_form(url, form, headers: {}, timeout: 8, basic_auth: nil)
    uri = URI(url)
    req = Net::HTTP::Post.new(uri)
    req.set_form_data(form)
    req.basic_auth(*basic_auth) if basic_auth
    request(req, uri, headers, timeout)
  end

  def post_raw(url, body, headers: {}, timeout: 8)
    uri = URI(url)
    req = Net::HTTP::Post.new(uri)
    req.body = body
    request(req, uri, headers, timeout)
  end

  def request(req, uri, headers, timeout)
    req["Accept"] = "application/json"
    headers.each { |k, v| req[k] = v }
    res = Net::HTTP.start(uri.host, uri.port, use_ssl: uri.scheme == "https",
                                              open_timeout: timeout, read_timeout: timeout) do |http|
      http.request(req)
    end
    body = begin
      res.body.to_s.empty? ? nil : JSON.parse(res.body)
    rescue JSON::ParserError
      :invalid
    end
    Response.new(status: res.code.to_i, body: body, raw: res.body)
  rescue Timeout::Error, SystemCallError, SocketError, OpenSSL::SSL::SSLError, IOError, Net::ProtocolError
    raise Error, "unavailable"
  end
end
