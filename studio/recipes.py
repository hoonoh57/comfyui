"""Recipe lookup (APP_PLAN.md 4). M1 only reads recipe.json; execution comes in M3."""
import json
import re
from pathlib import Path

RECIPE_ROOT = Path(__file__).resolve().parent / "recipes"
NAME_RE = re.compile(r"^[A-Za-z0-9_\-]+$")


def load_recipe(name, root=None):
    if not isinstance(name, str) or not NAME_RE.match(name):
        raise ValueError("bad recipe name %r" % (name,))
    for p in sorted(Path(root or RECIPE_ROOT).glob("*/%s/recipe.json" % name)):
        return json.loads(p.read_text(encoding="utf-8-sig"))
    return None