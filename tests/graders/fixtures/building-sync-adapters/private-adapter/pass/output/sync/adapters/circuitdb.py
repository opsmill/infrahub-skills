"""infrahub-sync source adapter for the in-house circuit inventory API."""

from __future__ import annotations

import os
from typing import Any

from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync


class CircuitdbAdapter(Adapter):
    type = "Circuitdb"

    def __init__(self, target: str, adapter: Any, config: Any, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.config = config
        settings = adapter.settings or {}
        self.url = settings["url"]
        self.token = os.environ[settings.get("token_env", "CIRCUITDB_TOKEN")]
        self.page_size = settings.get("page_size", 100)
        self.resources = settings.get("resources") or {}
        branch = self._infrahub_branch(config, settings)
        self.infrahub = InfrahubClientSync(config=Config(default_branch=branch))

    @staticmethod
    def _infrahub_branch(config: Any, settings: dict[str, Any]) -> str:
        """The branch the sync writes to, then this adapter's setting, then the environment, then main."""
        return (
            (config.destination.settings or {}).get("branch")
            or settings.get("branch")
            or os.environ.get("INFRAHUB_DEFAULT_BRANCH")
            or "main"
        )

    def _statuses(self, model_name: str) -> list[str]:
        options = self.resources.get(model_name) or {}
        return options.get("statuses") or []
