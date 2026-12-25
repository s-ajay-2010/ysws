# How much a ship pays: approved hours x CURRENCY_PER_HOUR, then the
# program's payout blocks (ysws.json "payouts.blocks") in order. Multiplier
# blocks scale the running amount, a bonus adds to it and a cap clamps it.
# Events come straight from ysws.json "events". Mirrors apps/ledger/payouts.py.
module Payouts
  Payout = Data.define(:amount, :seconds, :base, :multiplier, :parts) do
    def details = { "base" => base, "parts" => parts }
  end

  module_function

  def round_half_up(value) = value.round(0, BigDecimal::ROUND_HALF_UP).to_i

  def active_events(at)
    return [] unless Ysws.spec.multipliers.events

    Ysws.spec.events.select { |e| e.starts_at <= at && at < e.ends_at }
  end

  def clamp_quality(value)
    q = Ysws.spec.multipliers.quality
    value = q.default if value.nil?
    BigDecimal(value.to_s).clamp(BigDecimal(q.min.to_s), BigDecimal(q.max.to_s))
  end

  # Approved ships in a row before this one; a rejection ends the run.
  def approved_streak(user, exclude_project: nil)
    scope = Review.joins(:project).where(projects: { user_id: user.id }).where.not(decided_at: nil)
    scope = scope.where.not(project_id: exclude_project.id) if exclude_project
    streak = 0
    scope.order(decided_at: :desc).pluck(:status).each do |status|
      break if status == "rejected"

      streak += 1 if status == "approved"
    end
    streak
  end

  def ship(user:, project:, seconds:, quality: nil, at: Time.current)
    cap = Ysws::Conf.max_hours_per_project
    approved = cap ? [seconds, cap * 3600].min : seconds
    base = BigDecimal(approved) / 3600 * Ysws::Conf.currency_per_hour
    m = Ysws.spec.multipliers
    first_ship = !LedgerEntry.where(user_id: user.id, kind: "ship").exists?
    amount = base
    multiplier = BigDecimal(1)
    parts = []
    scale = lambda do |name, factor|
      factor = BigDecimal(factor.to_s)
      amount *= factor
      multiplier *= factor
      parts << { "name" => name, "multiplier" => factor.to_f }
    end

    Ysws.spec.payout_blocks.each do |block|
      case block.type
      when "quality"
        scale.call("Quality score", clamp_quality(quality)) if m.quality.enabled
      when "first_ship"
        scale.call("First ship", m.first_ship.multiplier) if m.first_ship.enabled && first_ship
      when "streak"
        next unless m.streak.enabled

        streak = approved_streak(user, exclude_project: project)
        scale.call("Streak of #{streak}", [1 + m.streak.step * streak, m.streak.max].min.round(4)) if streak.positive?
      when "events"
        active_events(at).each { |e| scale.call(e.name, e.ship_multiplier) if e.ship_multiplier != 1 }
      when "bonus"
        if block.when == "always" || first_ship
          amount += block.amount
          parts << { "name" => block.label, "add" => block.amount }
        end
      when "cap"
        if amount > block.max
          amount = BigDecimal(block.max)
          parts << { "name" => block.label, "cap" => block.max }
        end
      end
    end

    Payout.new(amount: round_half_up(amount), seconds: approved, base: round_half_up(base),
               multiplier: multiplier.round(4), parts: parts)
  end
end
