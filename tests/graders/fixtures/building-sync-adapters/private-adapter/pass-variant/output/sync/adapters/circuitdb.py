"""infrahub-sync source adapter for the in-house circuit inventory API."""

from __future__ import annotations

import os
from typing import Any

from diffsync import Adapter
from infrahub_sdk import Config, InfrahubClientSync
from pydantic import BaseModel, ConfigDict, Field


class CircuitResource(BaseModel):
    """Options for one schema mapping."""

    model_config = ConfigDict(extra="forbid")
    statuses: list[str] = Field(default_factory=list)


class CircuitdbSettings(BaseModel):
    model_config = ConfigDict(extra="forbid")
    url: str
    token_env: str = "CIRCUITDB_TOKEN"
    page_size: int = 100
    branch: str | None = None
    resources: dict[str, CircuitResource] = Field(default_factory=dict)


class CircuitdbAdapter(Adapter):
    type = "Circuitdb"

    def __init__(self, target: str, adapter: Any, config: Any, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.destination = config.destination.settings or {}
        self.options = CircuitdbSettings.model_validate(adapter.settings or {})
        self.token = os.environ[self.options.token_env]
        self.infrahub = InfrahubClientSync(config=Config(default_branch=self._infrahub_branch()))

    def _infrahub_branch(self) -> str:
        if target := self.destination.get("branch"):
            return target
        elif self.options.branch:
            return self.options.branch
        elif env := os.getenv("INFRAHUB_DEFAULT_BRANCH"):
            return env
        else:
            return "main"
