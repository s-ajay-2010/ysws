require "test_helper"

class SpecTest < ActiveSupport::TestCase
  test "defaults match the Django backend" do
    spec = Ysws.default_spec
    assert_equal "ari", spec.reviews.mode
    assert_equal %w[fraud first_pass second_pass], spec.reviews.stages
    assert spec.modules.shop
    assert_not spec.modules.airtable
    assert_equal %w[quality first_ship streak events], spec.payout_blocks.map(&:type)
  end

  test "every problem is listed at once" do
    error = assert_raises(Ysws::SpecError) do
      Ysws.parse_spec("reviews" => { "mode" => "x" }, "modules" => { "shop" => "yes" },
                      "ship_fields" => [{ "key" => "Bad Key", "label" => "x" }], "env" => { "lower" => 1 })
    end
    assert_equal 4, error.errors.size
    assert_includes error.errors, "reviews.mode: must be 'ari' or 'own'"
    assert_includes error.errors, "modules.shop: must be true or false"
  end

  test "env values are stringified and seed the environment without overriding it" do
    Dir.mktmpdir do |dir|
      File.write(File.join(dir, "ysws.json"), { env: { "PROGRAM_NAME" => "Spec Name", "LANG_REQUIRED" => %w[Rust Go],
                                                       "CURRENCY_NAME" => "Coins" }, modules: { shop: false } }.to_json)
      with_env("YSWS_SPEC" => File.join(dir, "ysws.json"), "PROGRAM_NAME" => nil, "LANG_REQUIRED" => nil,
               "CURRENCY_NAME" => "Real env wins", "ENABLE_SHOP" => nil) do
        Ysws.load_spec!(dir)
        assert_equal "Spec Name", Ysws::Conf.program_name
        assert_equal %w[Rust Go], Ysws::Conf.lang_required
        assert_equal "Real env wins", ENV["CURRENCY_NAME"]
        assert_not Ysws::Conf.shop_enabled?
      end
    end
  end

  test "the project check engine follows the language and file rules" do
    with_env("LANG_REQUIRED" => "Rust", "LANG_MIN_RATIO" => "0.8", "SOURCE_EXTENSIONS" => ".rs", "MIN_SOURCE_FILES" => "2") do
      ok = ProjectChecks.evaluate(languages: { "Rust" => 90, "Shell" => 500, "Python" => 10 }, file_paths: %w[a.rs b.rs], total_seconds: nil)
      assert_equal "pass", ok.status
      bad = ProjectChecks.evaluate(languages: { "Rust" => 50, "Python" => 50 }, file_paths: %w[a.rs], total_seconds: nil)
      assert_equal "fail", bad.status
      assert_equal 2, bad.reasons.size
      none = ProjectChecks.evaluate(languages: {}, file_paths: nil, total_seconds: nil)
      assert_equal "inconclusive", none.status
    end
  end
end
