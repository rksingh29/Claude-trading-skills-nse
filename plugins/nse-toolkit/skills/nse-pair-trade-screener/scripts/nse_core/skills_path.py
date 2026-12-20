"""Where the skill folders live: the installed package's _skills, or the repo's skills/ in a checkout."""
from __future__ import annotations

import os
from pathlib import Path


def skills_dir() -> Path:
    env = os.environ.get("NSE_SKILLS_DIR")
    here = Path(__file__).resolve().parent
    for cand in ([Path(env)] if env else []) + [here / "_skills", here.parents[1] / "skills"]:
        if cand.is_dir() and any(cand.glob("*/SKILL.md")):
            return cand
    raise FileNotFoundError("cannot find the skills folder; set NSE_SKILLS_DIR")
