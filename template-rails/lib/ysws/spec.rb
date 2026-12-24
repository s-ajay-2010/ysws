# frozen_string_literal: true

# The program's blueprint: ysws.json at the project root.
#
# Same file, same shape and same defaults as the Django backend
# (template/config/spec.py), so the YSWS builder writes one file for either
# backend. It holds:
#
# * env          - defaults for any environment variable. A real one wins.
# * reviews      - Ari ("ari") or the program's own pipeline ("own").
# * reviewer_pay - what a reviewer earns per completed review.
# * multipliers  - quality score, first-ship bonus, streaks, events.
# * events       - limited-time multipliers.
# * fraud        - thresholds for automatic fraud flags.
# * modules      - optional parts (shop, slack, airtable).
# * ship_fields  - extra questions participants answer when they ship.
# * payouts      - the ordered payout blocks.
#
# Everything is validated at boot; a bad file stops the process with every
# problem listed.
require "json"
require "time"

module Ysws
  STAGES = %w[fraud first_pass second_pass].freeze
  PASS_STAGES = %w[first_pass second_pass].freeze
  BUILTIN_STAGES = {
    "fraud" => ["Fraud check", "check"],
    "first_pass" => ["First pass", "review"],
    "second_pass" => ["Second pass", "review"]
  }.freeze
  STAGE_KINDS = %w[check review].freeze
  MAX_STAGES = 8
  FIELD_TYPES = %w[text long_text url number checkbox select].freeze
  MAX_FIELDS = 20
  BLOCK_TYPES = %w[quality first_ship streak events bonus cap].freeze
  DEFAULT_BLOCKS = [{ "type" => "quality" }, { "type" => "first_ship" },
                    { "type" => "streak" }, { "type" => "events" }].freeze
  KEY_RE = /\A[a-z][a-z0-9_]{1,30}\z/
  SLACK_ID_RE = /\A[UW][A-Z0-9]{2,30}\z/
  EMAIL_RE = /\A[^@\s]+@[^@\s]+\.[^@\s]+\z/

  StageSpec = Data.define(:key, :label, :kind, :admins_only)
  ShipField = Data.define(:key, :label, :type, :required, :help, :options)
  PayoutBlock = Data.define(:type, :amount, :max, :label, :when) do
    def self.of(type, amount: 0, max: 0, label: "", when_: "always")
      new(type: type, amount: amount, max: max, label: label, when: when_)
    end
  end
  QualityMultiplier = Data.define(:enabled, :min, :max, :default)
  FirstShipBonus = Data.define(:enabled, :multiplier)
  StreakBonus = Data.define(:enabled, :step, :max)
  Multipliers = Data.define(:quality, :first_ship, :streak, :events)
  EventSpec = Data.define(:name, :starts_at, :ends_at, :ship_multiplier, :reviewer_multiplier)
  ReviewerPay = Data.define(:enabled, :per_review)
  Fraud = Data.define(:max_hours_per_day, :max_hours_per_source_file,
                      :flag_untrusted_hackatime, :flag_shared_repos)
  Modules = Data.define(:shop, :slack, :airtable)
  Reviews = Data.define(:mode, :stages, :stage_specs, :claim_minutes, :draft_minutes,
                        :require_nda, :reviewers) do
    def stage(key) = stage_specs.find { |s| s.key == key }
    def keys_of_kind(kind) = stage_specs.select { |s| s.kind == kind }.map(&:key)
  end

  Spec = Data.define(:reviews, :reviewer_pay, :multipliers, :events, :fraud, :modules,
                     :ship_fields, :payout_blocks, :env) do
    def own_reviews? = reviews.mode == "own"
  end

  class SpecError < StandardError
    attr_reader :errors

    def initialize(errors)
      @errors = errors
      super("ysws.json:\n  - " + errors.join("\n  - "))
    end
  end

  # Parses and validates a decoded ysws.json (a Hash). Raises SpecError
  # listing every problem.
  class SpecParser
    def self.parse(data) = new.parse(data)

    def initialize
      @errors = []
    end

    def parse(data)
      raise SpecError, ["the file must hold a JSON object"] unless data.is_a?(Hash)

      spec = Spec.new(
        reviews: parse_reviews(section(data, "reviews")),
        reviewer_pay: parse_reviewer_pay(section(data, "reviewer_pay")),
        multipliers: parse_multipliers(section(data, "multipliers")),
        events: parse_events(data["events"] || []),
        fraud: parse_fraud(section(data, "fraud")),
        modules: parse_modules(section(data, "modules")),
        ship_fields: parse_fields(data["ship_fields"] || []),
        payout_blocks: parse_blocks(section(data, "payouts").fetch("blocks", DEFAULT_BLOCKS)),
        env: parse_env(section(data, "env"))
      )
      raise SpecError, @errors if @errors.any?

      spec
    end

    private

    def section(data, key)
      value = data[key] || {}
      return value if value.is_a?(Hash)

      @errors << "#{key}: must be an object"
      {}
    end

    def num(where, value, default, lo: nil, hi: nil, integer: false)
      return default if value.nil?
      unless value.is_a?(Numeric) && !value.is_a?(TrueClass) && !value.is_a?(FalseClass)
        @errors << "#{where}: must be a number"
        return default
      end
      if integer && value.to_f != value.to_f.floor
        @errors << "#{where}: must be a whole number"
        return default
      end
      @errors << "#{where}: must be at least #{fmt(lo)}" if !lo.nil? && value < lo
      @errors << "#{where}: must be at most #{fmt(hi)}" if !hi.nil? && value > hi
      integer ? value.to_i : value.to_f
    end

    def fmt(n) = n.is_a?(Float) && n == n.floor ? n.to_i.to_s : n.to_s

    def bool(where, value, default)
      return default if value.nil?
      return value if value == true || value == false

      @errors << "#{where}: must be true or false"
      default
    end

    def text(value, limit) = value.to_s.strip[0, limit]

    def or_else(value, fallback) = value.empty? ? fallback : value

    def parse_reviews(r)
      mode = r.fetch("mode", "ari")
      unless %w[ari own].include?(mode)
        @errors << "reviews.mode: must be 'ari' or 'own'"
        mode = "ari"
      end
      specs = parse_stages(r.fetch("stages", STAGES))
      keys = specs.map(&:key)
      if mode == "own" && !PASS_STAGES.all? { |k| keys.include?(k) }
        @errors << "reviews.stages: own reviews need both first_pass and second_pass"
      end
      reviewers = parse_reviewers(r["reviewers"])
      reviews = Reviews.new(
        mode: mode, stages: keys, stage_specs: specs,
        claim_minutes: num("reviews.claim_minutes", r["claim_minutes"], 60, lo: 5, hi: 14 * 24 * 60, integer: true),
        draft_minutes: num("reviews.draft_minutes", r["draft_minutes"], 24 * 60, lo: 0, hi: 30 * 24 * 60, integer: true),
        require_nda: bool("reviews.require_nda", r["require_nda"], false),
        reviewers: reviewers
      )
      needed = reviews.keys_of_kind("review").size
      if mode == "own" && reviewers && reviewers.size < needed
        @errors << "reviews.reviewers: #{needed} review stages need at least #{needed} reviewers " \
                   "(each review stage is done by a different person); #{reviewers.size} listed"
      end
      reviews
    end

    def parse_stages(raw)
      unless raw.is_a?(Array) && raw.any?
        @errors << "reviews.stages: must be a non-empty list"
        raw = STAGES
      end
      @errors << "reviews.stages: at most #{MAX_STAGES} stages" if raw.size > MAX_STAGES
      out = []
      raw.first(MAX_STAGES).each_with_index do |item, i|
        where = "reviews.stages[#{i}]"
        if item.is_a?(String)
          if BUILTIN_STAGES.key?(item)
            out << StageSpec.new(item, *BUILTIN_STAGES[item], false)
          else
            @errors << "reviews.stages: unknown stage(s) #{item}"
          end
          next
        end
        unless item.is_a?(Hash)
          @errors << "#{where}: must be a stage name or an object"
          next
        end
        key = item["key"].to_s
        if BUILTIN_STAGES.key?(key)
          label, kind = BUILTIN_STAGES[key]
          out << StageSpec.new(key, or_else(text(item["label"], 40), label), kind, false)
          next
        end
        unless KEY_RE.match?(key)
          @errors << "#{where}.key: lower-case letters, digits and _ (2-31 chars)"
          next
        end
        label = text(item["label"], 40)
        @errors << "#{where}.label: give the stage a name" if label.empty?
        kind = item.fetch("kind", "review")
        unless STAGE_KINDS.include?(kind)
          @errors << "#{where}.kind: must be 'check' or 'review'"
          kind = "review"
        end
        admins_only = bool("#{where}.admins_only", item["admins_only"], false)
        out << StageSpec.new(key, label.empty? ? key : label, kind, admins_only)
      end
      keys = out.map(&:key)
      @errors << "reviews.stages: must be a list without repeats" if keys.uniq.size != keys.size
      out
    end

    def parse_reviewers(value)
      return nil if value.nil?
      unless value.is_a?(Array)
        @errors << "reviews.reviewers: must be a list of Slack IDs or emails"
        return []
      end
      out = []
      value.each do |item|
        t = item.is_a?(String) ? item.strip : ""
        if EMAIL_RE.match?(t)
          t = t.downcase
        elsif !SLACK_ID_RE.match?(t)
          @errors << "reviews.reviewers: #{item.to_s[0, 60].inspect} isn't a Slack ID or an email"
          next
        end
        out << t unless out.include?(t)
      end
      @errors << "reviews.reviewers: at most 500" if out.size > 500
      out
    end

    def parse_reviewer_pay(p)
      ReviewerPay.new(
        enabled: bool("reviewer_pay.enabled", p["enabled"], false),
        per_review: num("reviewer_pay.per_review", p["per_review"], 0, lo: 0, hi: 100_000, integer: true)
      )
    end

    def parse_multipliers(m)
      q = m["quality"] || {}
      f = m["first_ship"] || {}
      s = m["streak"] || {}
      quality = QualityMultiplier.new(
        enabled: bool("multipliers.quality.enabled", q["enabled"], false),
        min: num("multipliers.quality.min", q["min"], 0.5, lo: 0, hi: 10),
        max: num("multipliers.quality.max", q["max"], 2.0, lo: 0, hi: 10),
        default: num("multipliers.quality.default", q["default"], 1.0, lo: 0, hi: 10)
      )
      if quality.min > quality.max
        @errors << "multipliers.quality: min can't be above max"
      elsif !(quality.min..quality.max).cover?(quality.default)
        @errors << "multipliers.quality.default: must be between min and max"
      end
      Multipliers.new(
        quality: quality,
        first_ship: FirstShipBonus.new(
          enabled: bool("multipliers.first_ship.enabled", f["enabled"], false),
          multiplier: num("multipliers.first_ship.multiplier", f["multiplier"], 1.5, lo: 0, hi: 10)
        ),
        streak: StreakBonus.new(
          enabled: bool("multipliers.streak.enabled", s["enabled"], false),
          step: num("multipliers.streak.step", s["step"], 0.1, lo: 0, hi: 5),
          max: num("multipliers.streak.max", s["max"], 1.5, lo: 1, hi: 10)
        ),
        events: bool("multipliers.events", m["events"], false)
      )
    end

    ISO_RE = /\A\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?(Z|[+-]\d{2}:?\d{2})?\z/

    # Like Python's datetime.fromisoformat: a value without a zone is UTC.
    def time_at(where, value)
      text = value.to_s.strip
      match = ISO_RE.match(text)
      if match
        begin
          return Time.parse(match[1] ? text : "#{text} UTC").utc
        rescue ArgumentError
          nil
        end
      end
      @errors << "#{where}: must be an ISO date-time like 2026-07-01T00:00:00Z"
      nil
    end

    def parse_events(raw)
      unless raw.is_a?(Array)
        @errors << "events: must be a list"
        return []
      end
      raw.each_with_index.filter_map do |e, i|
        where = "events[#{i}]"
        unless e.is_a?(Hash) && !e["name"].to_s.strip.empty?
          @errors << "#{where}: needs a name"
          next
        end
        starts = time_at("#{where}.starts_at", e["starts_at"])
        ends = time_at("#{where}.ends_at", e["ends_at"])
        @errors << "#{where}: must end after it starts" if starts && ends && ends <= starts
        next unless starts && ends

        EventSpec.new(
          name: e["name"].to_s.strip[0, 120], starts_at: starts, ends_at: ends,
          ship_multiplier: num("#{where}.ship_multiplier", e["ship_multiplier"], 1.0, lo: 0, hi: 10),
          reviewer_multiplier: num("#{where}.reviewer_multiplier", e["reviewer_multiplier"], 1.0, lo: 0, hi: 10)
        )
      end
    end

    def parse_fraud(fr)
      Fraud.new(
        max_hours_per_day: num("fraud.max_hours_per_day", fr["max_hours_per_day"], 14.0, lo: 1, hi: 24),
        max_hours_per_source_file: num("fraud.max_hours_per_source_file", fr["max_hours_per_source_file"], 10.0, lo: 0.1, hi: 1000),
        flag_untrusted_hackatime: bool("fraud.flag_untrusted_hackatime", fr["flag_untrusted_hackatime"], true),
        flag_shared_repos: bool("fraud.flag_shared_repos", fr["flag_shared_repos"], true)
      )
    end

    def parse_modules(mo)
      Modules.new(
        shop: bool("modules.shop", mo["shop"], true),
        slack: bool("modules.slack", mo["slack"], true),
        airtable: bool("modules.airtable", mo["airtable"], false)
      )
    end

    def parse_fields(raw)
      unless raw.is_a?(Array)
        @errors << "ship_fields: must be a list"
        return []
      end
      @errors << "ship_fields: at most #{MAX_FIELDS} fields" if raw.size > MAX_FIELDS
      out = []
      raw.first(MAX_FIELDS).each_with_index do |item, i|
        where = "ship_fields[#{i}]"
        unless item.is_a?(Hash)
          @errors << "#{where}: must be an object"
          next
        end
        key = item["key"].to_s
        unless KEY_RE.match?(key)
          @errors << "#{where}.key: lower-case letters, digits and _ (2-31 chars)"
          next
        end
        label = text(item["label"], 80)
        @errors << "#{where}.label: give the field a question" if label.empty?
        ftype = item.fetch("type", "text")
        unless FIELD_TYPES.include?(ftype)
          @errors << "#{where}.type: one of #{FIELD_TYPES.join(', ')}"
          ftype = "text"
        end
        options = []
        if ftype == "select"
          raw_options = item["options"].is_a?(Array) ? item["options"] : []
          options = raw_options.map { |o| text(o, 80) }.reject(&:empty?).uniq
          @errors << "#{where}.options: a dropdown needs 1 to 30 choices" unless (1..30).cover?(options.size)
        end
        out << ShipField.new(
          key: key, label: label.empty? ? key : label, type: ftype,
          required: bool("#{where}.required", item["required"], false),
          help: text(item["help"], 200), options: options
        )
      end
      keys = out.map(&:key)
      @errors << "ship_fields: two fields share a key" if keys.uniq.size != keys.size
      out
    end

    def parse_blocks(raw)
      unless raw.is_a?(Array)
        @errors << "payouts.blocks: must be a list"
        raw = DEFAULT_BLOCKS
      end
      @errors << "payouts.blocks: at most 20 blocks" if raw.size > 20
      seen = []
      out = []
      raw.first(20).each_with_index do |item, i|
        where = "payouts.blocks[#{i}]"
        btype = item.is_a?(Hash) ? item["type"] : nil
        unless BLOCK_TYPES.include?(btype)
          @errors << "#{where}.type: one of #{BLOCK_TYPES.join(', ')}"
          next
        end
        case btype
        when "quality", "first_ship", "streak", "events"
          @errors << "#{where}: #{btype} can only appear once" if seen.include?(btype)
          seen << btype
          out << PayoutBlock.of(btype)
        when "bonus"
          if item["amount"].nil?
            @errors << "#{where}.amount: must be at least 1"
            next
          end
          when_ = item.fetch("when", "always")
          unless %w[always first_ship].include?(when_)
            @errors << "#{where}.when: 'always' or 'first_ship'"
            when_ = "always"
          end
          out << PayoutBlock.of("bonus",
                                amount: num("#{where}.amount", item["amount"], 0, lo: 1, hi: 100_000, integer: true),
                                label: or_else(text(item["label"], 60), "Bonus"), when_: when_)
        when "cap"
          if item["max"].nil?
            @errors << "#{where}.max: must be at least 1"
            next
          end
          out << PayoutBlock.of("cap",
                                max: num("#{where}.max", item["max"], 0, lo: 1, hi: 10_000_000, integer: true),
                                label: or_else(text(item["label"], 60), "Payout cap"))
        end
      end
      out
    end

    def parse_env(env)
      env.each_with_object({}) do |(key, value), out|
        unless key.is_a?(String) && key.match?(/\A[A-Z0-9_]+\z/) && key.match?(/[A-Z]/)
          @errors << "env: #{key.inspect} isn't an environment variable name"
          next
        end
        value = value.map(&:to_s).join(",") if value.is_a?(Array)
        value = value ? "true" : "false" if value == true || value == false
        out[key] = value.nil? ? "" : value.to_s
      end
    end
  end

  class << self
    attr_writer :spec

    def spec
      @spec ||= default_spec
    end

    def default_spec = SpecParser.parse({})

    def parse_spec(data) = SpecParser.parse(data)

    # Env defaults the spec implies on top of its own "env" block.
    def spec_env_defaults(spec)
      implied = {
        "REVIEW_BACKEND" => spec.own_reviews? ? "local" : "external",
        "ENABLE_SHOP" => spec.modules.shop ? "true" : "false"
      }
      implied["AIRTABLE_SYNC_ENABLED"] = "false" unless spec.modules.airtable
      implied.merge(spec.env)
    end

    # Reads ysws.json (or YSWS_SPEC) and seeds env defaults from it. The test
    # suite runs on the defaults unless YSWS_SPEC is set explicitly.
    def load_spec!(root)
      explicit = ENV["YSWS_SPEC"].to_s
      if explicit.empty? && ENV["RAILS_ENV"] == "test"
        @spec = default_spec
        return @spec
      end
      path = explicit.empty? ? File.join(root, "ysws.json") : explicit
      unless File.exist?(path)
        @spec = default_spec
        return @spec
      end
      begin
        data = JSON.parse(File.read(path))
      rescue JSON::ParserError => e
        raise SpecError, ["isn't valid JSON (#{e.message.lines.first&.strip})"]
      end
      @spec = parse_spec(data)
      spec_env_defaults(@spec).each { |k, v| ENV[k] = v unless ENV.key?(k) }
      @spec
    end
  end
end
