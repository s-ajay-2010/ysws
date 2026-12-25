# The program's own ship questions (ship_fields in ysws.json). Answers live
# in Project#extra. Mirrors apps/projects/fields.py.
module ShipFields
  TEXT_LIMITS = { "text" => 200, "long_text" => 5000, "url" => 500 }.freeze

  class Invalid < StandardError
    attr_reader :errors

    def initialize(errors)
      super("invalid ship field answers")
      @errors = errors
    end
  end

  module_function

  def fields = Ysws.spec.ship_fields

  # Merges `data` into `current` after checking each value. nil or "" clears.
  def clean(data, current = {})
    raise Invalid, { "extra" => "Must be an object of answers." } unless data.is_a?(Hash)

    by_key = fields.index_by(&:key)
    out = (current || {}).select { |k, _| by_key.key?(k) }
    errors = {}
    data.each do |key, value|
      field = by_key[key.to_s]
      if field.nil?
        errors[key.to_s] = "This program doesn't ask that."
        next
      end
      if value.nil? || value == ""
        out.delete(key.to_s)
        next
      end
      begin
        out[key.to_s] = clean_value(field, value)
      rescue ArgumentError => e
        errors[key.to_s] = e.message
      end
    end
    raise Invalid, errors if errors.any?

    out
  end

  def clean_value(field, value)
    case field.type
    when "checkbox"
      raise ArgumentError, "Must be true or false." unless [true, false].include?(value)

      return value
    when "number"
      raise ArgumentError, "Must be a number." unless value.is_a?(Numeric)
      raise ArgumentError, "Too large." if value.abs > 1e9

      return value
    end
    raise ArgumentError, "Must be text." unless value.is_a?(String)

    value = value.strip
    if field.type == "select"
      raise ArgumentError, "Pick one of the choices." unless field.options.include?(value)

      return value
    end
    limit = TEXT_LIMITS.fetch(field.type)
    raise ArgumentError, "At most #{limit} characters." if value.length > limit
    raise ArgumentError, "Must be a link starting with https://." if field.type == "url" && !http_url?(value)

    value
  end

  def http_url?(value)
    uri = URI(value)
    %w[http https].include?(uri.scheme) && uri.host.present?
  rescue URI::InvalidURIError
    false
  end

  def missing(project)
    extra = project.extra || {}
    fields.select { |f| f.required && [nil, "", false].include?(extra[f.key]) }.map(&:key)
  end

  def describe(project)
    extra = project.extra || {}
    fields.map { |f| { key: f.key, label: f.label, type: f.type, value: extra[f.key] } }
  end

  def public_list
    fields.map { |f| { key: f.key, label: f.label, type: f.type, required: f.required, help: f.help, options: f.options } }
  end
end
