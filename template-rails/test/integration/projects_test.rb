require "test_helper"

class ProjectsTest < ActionDispatch::IntegrationTest
  setup do
    @user = sign_in
  end

  def make_project(**attrs)
    @user.projects.create!({ name: "Thing", repo_url: "https://github.com/me/thing", demo_url: "https://thing.dev" }.merge(attrs))
  end

  test "create, list, show, update and delete own projects (trailing slashes too)" do
    api(:post, "/api/v1/projects/", body: { name: "  Robot ", repo_url: "https://github.com/Me/robot.git/tree/main",
                                            demo_url: "https://robot.dev", state: "approved" })
    assert_response :created
    id = json["id"]
    assert_equal "Robot", json["name"]
    assert_equal "https://github.com/Me/robot", json["repo_url"]
    assert_equal "draft", json["state"], "state is server-owned"

    get "/api/v1/projects/"
    assert_equal [id], json["results"].map { |p| p["id"] }

    api(:patch, "/api/v1/projects/#{id}/", body: { description: "beeps" })
    assert_response :ok
    assert_equal "beeps", json["description"]

    api(:delete, "/api/v1/projects/#{id}/")
    assert_response :no_content
    assert_not Project.exists?(id)
  end

  test "bad fields come back keyed by field" do
    api(:post, "/api/v1/projects/", body: { name: "", repo_url: "https://gitlab.com/x/y", demo_url: "ftp://x" })
    assert_response :bad_request
    assert_equal %w[demo_url name repo_url], json.keys.sort
  end

  test "ship fields from ysws.json are validated" do
    use_spec("ship_fields" => [{ "key" => "video", "label" => "Video", "type" => "url", "required" => true }])
    api(:post, "/api/v1/projects/", body: { name: "X", extra: { video: "not a link", other: 1 } })
    assert_response :bad_request
    assert_equal %w[other video], json["extra"].keys.sort

    get "/api/v1/session"
    assert_equal "video", json["rules"]["ship_fields"].first["key"]
  end

  test "someone else's project: reads are 404, writes are 403" do
    other = create_user.projects.create!(name: "Theirs")
    get "/api/v1/projects/#{other.id}/"
    assert_response :not_found
    api(:patch, "/api/v1/projects/#{other.id}/", body: { name: "Mine now" })
    assert_response :forbidden
    assert_equal "Theirs", other.reload.name
  end

  test "signed-out requests are refused" do
    api(:post, "/api/v1/auth/logout")
    get "/api/v1/projects/"
    assert_response :forbidden
    assert_equal "not_authenticated", json["code"]
  end

  # -- ship -----------------------------------------------------------------
  def stub_github(languages: { "Ruby" => 9000 }, paths: %w[a.rb b.rb])
    stub_request(:get, "https://api.github.com/repos/me/thing/languages").to_return(status: 200, body: languages.to_json)
    stub_request(:get, "https://api.github.com/repos/me/thing/git/trees/HEAD?recursive=1")
      .to_return(status: 200, body: { tree: paths.map { |p| { path: p, type: "blob" } } }.to_json)
  end

  def link_hackatime(project, seconds: 7200)
    HackatimeAccount.create!(user: @user, hackatime_user_id: "42", access_token: "ht-token")
    project.hackatime_links.create!(name: "thing")
    stub_request(:get, %r{\Ahttps://hackatime.test/api/v1/users/42/stats})
      .to_return(status: 200, body: { data: { total_seconds: seconds, languages: [{ name: "Ruby", total_seconds: seconds }] } }.to_json)
  end

  test "ship sends a ready project to Ari, signed, and locks it" do
    project = make_project
    link_hackatime(project)
    stub_github
    ari = stub_request(:post, "https://ari.test/api/ingest/prog-1").with do |req|
      body = JSON.parse(req.body)
      req.headers["X-Ari-Signature"] == OpenSSL::HMAC.hexdigest("SHA256", "ari-signing-secret", req.body) &&
        body["external_id"] == project.id.to_s && body["maker"]["program_minutes"] == 120 &&
        body["hackatime_projects"] == ["thing"]
    end.to_return(status: 200, body: { id: "sub-1", status: "accepted" }.to_json)

    api(:post, "/api/v1/projects/#{project.id}/ship/")
    assert_response :ok
    assert_requested ari
    assert_equal "in_review", json["state"]
    assert_equal "pass", json["check"]["status"]
    assert_equal "sub-1", json["review"]["ari_id"]
    assert AuditEvent.exists?(action: "review.submitted", target_id: project.id.to_s)

    api(:patch, "/api/v1/projects/#{project.id}/", body: { name: "Changed" })
    assert_response :conflict
    assert_equal "project_locked", json["code"]

    api(:post, "/api/v1/projects/#{project.id}/ship/")
    assert_response :conflict
    assert_equal "already_in_review", json["code"]
  end

  test "ship lists what's missing" do
    project = make_project(demo_url: "")
    stub_github
    api(:post, "/api/v1/projects/#{project.id}/ship/")
    assert_response :conflict
    assert_equal "incomplete_submission", json["code"]
    assert_includes json["fields"], "demo_url"
    assert_includes json["fields"], "hackatime"
    assert_equal "draft", project.reload.state
  end

  test "a failed check holds the project at needs_checkpoint without calling Ari" do
    with_env("LANG_REQUIRED" => "Java", "LANG_MIN_RATIO" => "0.9") do
      project = make_project
      link_hackatime(project)
      stub_github
      api(:post, "/api/v1/projects/#{project.id}/ship/")
      assert_response :ok
      assert_equal "needs_checkpoint", json["state"]
      assert_equal "fail", json["check"]["status"]
      assert_match(/Java is 0.0% of the code; 90% is required/, json["check"]["reasons"].first)
      assert_not_requested :post, "https://ari.test/api/ingest/prog-1"
    end
  end

  test "Ari down: the ship rolls back and can be retried" do
    project = make_project
    link_hackatime(project)
    stub_github
    stub_request(:post, "https://ari.test/api/ingest/prog-1").to_return(status: 500)
    api(:post, "/api/v1/projects/#{project.id}/ship/")
    assert_response 500
    assert_equal "review_unavailable", json["code"]
    assert_equal "draft", project.reload.state
    assert_nil project.review
  end

  test "own review mode is refused by this backend" do
    use_spec("reviews" => { "mode" => "own" })
    project = make_project
    api(:post, "/api/v1/projects/#{project.id}/ship/")
    assert_response 501
    assert_equal "own_reviews_unsupported", json["code"]
  end

  test "hackatime links: only the owner's projects, once each" do
    project = make_project
    other = make_project(name: "Other")
    HackatimeAccount.create!(user: @user, hackatime_user_id: "42", access_token: "ht-token")
    stub_request(:get, "https://hackatime.test/api/v1/authenticated/projects")
      .to_return(status: 200, body: { projects: [{ name: "thing", total_seconds: 100 }, { name: "side", total_seconds: 50 }] }.to_json)

    api(:put, "/api/v1/projects/#{project.id}/hackatime/", body: { names: ["thing"] })
    assert_response :ok
    assert_equal ["thing"], json["hackatime_projects"]

    api(:put, "/api/v1/projects/#{other.id}/hackatime/", body: { names: ["thing"] })
    assert_response :bad_request
    assert_match(/already linked/, json["detail"])

    api(:put, "/api/v1/projects/#{other.id}/hackatime/", body: { names: ["not-mine"] })
    assert_response :bad_request

    get "/api/v1/hackatime/projects"
    assert_equal %w[thing side], json.map { |p| p["name"] }
  end
end
