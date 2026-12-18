"""The program's own ysws.json is valid, and so is the environment it implies."""

from __future__ import annotations

import json

import pytest
from django.conf import settings

from config.env import Env
from config.flags import load_env_flags
from config.spec import parse_spec, spec_env_defaults

SPEC = settings.BASE_DIR / "ysws.json"


@pytest.mark.skipif(not SPEC.exists(), reason="no ysws.json in this checkout")
def test_ysws_json_is_valid():
    spec = parse_spec(json.loads(SPEC.read_text()))
    env = Env(environ={k: v for k, v in spec_env_defaults(spec).items() if v != ""})
    load_env_flags(env)
    assert env.errors == []
