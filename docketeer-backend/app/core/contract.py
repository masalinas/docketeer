"""Contract path resolution shared by backend parity tests and tooling."""

from __future__ import annotations

import os
from pathlib import Path

BACKEND_ROOT = Path(__file__).resolve().parents[2]


def resolve_contract_path(explicit_path: str | None = None) -> Path:
    """Resolve `contracts/openapi.yaml` across env var, packaged, and multirepo sibling layouts."""
    candidates: list[Path] = []
    if explicit_path:
        candidates.append(Path(explicit_path))
    env_path = os.getenv("CONTRACT_PATH")
    if env_path:
        candidates.append(Path(env_path))

    candidates.extend(
        [
            BACKEND_ROOT.parent / "contracts" / "openapi.yaml",
            BACKEND_ROOT.parent / "docketeer-store" / "contracts" / "openapi.yaml",
        ]
    )

    for candidate in candidates:
        resolved = candidate.expanduser().resolve()
        if resolved.is_file():
            return resolved

    searched = ", ".join(str(c) for c in candidates)
    raise FileNotFoundError(f"Could not locate contracts/openapi.yaml. Searched: {searched}")
