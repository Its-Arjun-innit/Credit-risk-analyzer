"""The free hosts install from their own lists. They must match what was tested."""

import re
import tomllib

from src.db import ROOT


def packages(lines):
    pairs = [re.fullmatch(r"([\w-]+)(?:==(\S+))?", x.strip()) for x in lines if x.strip() and x[0] != "#"]
    return {m[1].lower(): m[2] for m in pairs if m}


LOCK = packages((ROOT / "requirements.lock").read_text().splitlines())
LOCK["xgboost-cpu"] = LOCK["xgboost"]  # the same library without GPU support


def test_vercel_installs_what_the_api_image_installs():
    listed = packages(tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["dependencies"])
    assert listed.keys() == packages((ROOT / "api/requirements.txt").read_text().splitlines()).keys()
    assert listed == {name: LOCK[name] for name in listed}


def test_streamlit_cloud_installs_the_locked_versions():
    listed = packages((ROOT / "app/requirements.txt").read_text().splitlines())
    assert listed and listed == {name: LOCK[name] for name in listed}
