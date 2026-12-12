# checks/check_allocation.py
import importlib

from infrahub_sdk.checks import InfrahubCheck


def _shared(module: str):
    """Import netdomain.<module> from this commit in the worker, by name locally."""
    commit = __package__.rpartition(".")[0] if __package__ else ""
    if commit:  # worker: __package__ is commits.<sha>.checks
        return importlib.import_module(f"{commit}.netdomain.{module}")
    return importlib.import_module(f"netdomain.{module}")


plan = _shared("allocation").plan


class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data: dict) -> None:
        for problem in plan(data):
            self.log_error(message=problem)
