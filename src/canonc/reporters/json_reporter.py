import json
from dataclasses import asdict

from ..models.diagnostic import Diagnostic


def render(diagnostics: list[Diagnostic]) -> str:
    return json.dumps({"diagnostics": [asdict(d) for d in diagnostics]},
                      ensure_ascii=False, sort_keys=True, indent=2)
