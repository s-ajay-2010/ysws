"""The configurable project check engine and the program identity settings."""

from __future__ import annotations

import pytest

from apps.projects.checks import CheckInput, CheckRules, CheckStatus, evaluate
from config.env import Env
from config.flags import load_env_flags

JAVA = CheckRules(
    required_languages=("Java",),
    min_ratio=0.9,
    capped_languages=("Kotlin", "Scala"),
    capped_max_ratio=0.02,
    source_extensions=(".java",),
    min_source_files=3,
    ignore_langs=("Shell",),
)
JAVA_FILES = ["src/A.java", "src/B.java", "src/C.java", "README.md"]


def test_default_rules_accept_anything_even_without_data():
    assert evaluate(CheckInput(), CheckRules()).status is CheckStatus.PASSED
    result = evaluate(CheckInput(languages={"COBOL": 10}), CheckRules())
    assert result.status is CheckStatus.PASSED and result.reasons == []


def test_java_preset_passes_a_java_project():
    data = CheckInput(languages={"Java": 990, "Kotlin": 10, "Shell": 5000}, file_paths=JAVA_FILES)
    result = evaluate(data, JAVA)
    assert result.status is CheckStatus.PASSED
    assert result.metrics["language_ratio"] == pytest.approx(0.99)
    assert result.metrics["source_files"] == 3 and result.metrics["total_files"] == 4


def test_language_share_is_case_insensitive_and_reports_every_problem():
    data = CheckInput(languages={"java": 50, "KOTLIN": 50}, file_paths=["A.java"])
    result = evaluate(data, JAVA)
    assert result.status is CheckStatus.FAIL
    assert len(result.reasons) == 3  # share, cap and file count
    assert any("Java is 50.0%" in r for r in result.reasons)
    assert any("at most 2%" in r for r in result.reasons)
    assert any("only 1 source files" in r for r in result.reasons)


def test_several_required_languages_count_together():
    rules = CheckRules(required_languages=("JavaScript", "TypeScript"), min_ratio=0.8)
    data = CheckInput(languages={"JavaScript": 50, "TypeScript": 40, "Python": 10})
    assert evaluate(data, rules).status is CheckStatus.PASSED


def test_language_rules_without_data_are_inconclusive():
    result = evaluate(CheckInput(languages={"Shell": 10}), JAVA)
    assert result.status is CheckStatus.INCONCLUSIVE


def test_file_count_is_skipped_when_the_file_list_is_unknown():
    data = CheckInput(languages={"Java": 100}, file_paths=None)
    assert evaluate(data, JAVA).status is CheckStatus.PASSED


def test_min_hours_only_applies_when_time_is_known():
    rules = CheckRules(min_hours=10)
    assert evaluate(CheckInput(total_seconds=9 * 3600), rules).status is CheckStatus.FAIL
    assert evaluate(CheckInput(total_seconds=10 * 3600), rules).status is CheckStatus.PASSED
    assert evaluate(CheckInput(total_seconds=None), rules).status is CheckStatus.PASSED


def test_extra_checks_add_reasons():
    def needs_readme(data):
        paths = [p.lower() for p in data.file_paths or ()]
        return [] if "readme.md" in paths else ["add a README.md"]

    ok = evaluate(CheckInput(file_paths=["README.md"]), CheckRules(), [needs_readme])
    bad = evaluate(CheckInput(file_paths=["main.py"]), CheckRules(), [needs_readme])
    assert ok.status is CheckStatus.PASSED
    assert bad.status is CheckStatus.FAIL and bad.reasons == ["add a README.md"]


def no_godot(data):
    """Used by test_project_checks_setting_is_applied through PROJECT_CHECKS."""
    return ["no GDScript here"] if "GDScript" in data.languages else []


def test_project_checks_setting_is_applied(settings, make_user, monkeypatch):
    from apps.projects import services
    from apps.projects.models import Project

    settings.PROJECT_CHECKS = ("tests.test_checks.no_godot",)
    monkeypatch.setattr(services, "_from_github", lambda p: ({"GDScript": 10}, [], None))
    monkeypatch.setattr(services, "_from_hackatime", lambda p: ({}, None))
    project = Project.objects.create(user=make_user(), name="Game")

    outcome = services.run_project_check(project)

    assert outcome.result.status is CheckStatus.FAIL
    project.refresh_from_db()
    assert project.check_status == "fail" and project.check_reasons == ["no GDScript here"]


# -- config/flags.py ----------------------------------------------------------


def test_program_identity_is_read_from_the_environment():
    flags = load_env_flags(
        Env(
            {
                "PROGRAM_NAME": "Rust Island",
                "CURRENCY_NAME": "Crabs",
                "CURRENCY_SYMBOL": "CR",
                "PROGRAM_TRACK": "hardware",
            }
        )
    )
    assert flags.program.name == "Rust Island"
    assert flags.program.slug == "rust-island"
    assert flags.program.currency_name == "Crabs" and flags.program.currency_symbol == "CR"
    assert flags.program.track == "hardware"


def test_rules_are_parsed_and_extensions_get_a_dot():
    flags = load_env_flags(
        Env({"LANG_REQUIRED": "Rust", "LANG_MIN_RATIO": "0.8", "SOURCE_EXTENSIONS": "rs, .toml"})
    )
    assert flags.lang_required == ("Rust",) and flags.lang_min_ratio == 0.8
    assert flags.source_extensions == (".rs", ".toml")


@pytest.mark.parametrize(
    ("values", "message"),
    [
        ({"PROGRAM_SLUG": "Not A Slug"}, "PROGRAM_SLUG"),
        ({"LANG_MIN_RATIO": "0.5"}, "needs LANG_REQUIRED"),
        ({"MIN_SOURCE_FILES": "3"}, "needs SOURCE_EXTENSIONS"),
        ({"LANG_REQUIRED": "Java", "LANG_CAPPED": "java"}, "cannot be both"),
    ],
)
def test_inconsistent_rules_are_reported(values, message):
    env = Env(values)
    load_env_flags(env)
    assert any(message in error for error in env.errors), env.errors


def test_program_name_and_currency_reach_the_pages(client, settings):
    from config.flags import Program

    settings.PROGRAM = Program(name="Rust Island", currency_name="Crabs", currency_symbol="CR")
    page = client.get("/").content.decode()
    assert "<title>Rust Island</title>" in page
    assert "Crabs" in page and "CR per approved hour" in page


def test_ari_payload_carries_the_program(settings, make_user):
    from apps.projects.models import Project
    from apps.reviews.services import build_payload
    from config.flags import Program

    settings.PROGRAM = Program(name="Rust Island", slug="rust-island", track="hardware")
    project = Project.objects.create(user=make_user(), name="Bot")
    payload = build_payload(project)
    assert payload["track"] == "hardware"
    assert payload["meta"] == {"program": "Rust Island", "program_slug": "rust-island"}


def test_no_template_has_a_multi_line_hash_comment():
    """``{# #}`` is single-line only in Django; a multi-line one renders as text."""
    import re
    from pathlib import Path

    from django.conf import settings

    pattern = re.compile(r"\{#(?:(?!#\}).)*\n", re.S)
    bad = [
        str(path)
        for path in Path(settings.BASE_DIR, "templates").rglob("*.html")
        if pattern.search(path.read_text())
    ]
    assert not bad, bad
