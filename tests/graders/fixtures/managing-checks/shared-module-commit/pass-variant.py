import importlib

from infrahub_sdk.checks import InfrahubCheck


def _shared(module: str):
    parent = __package__.rpartition(".")[0] if __package__ else ""
    if parent:
        return importlib.import_module(f"{parent}.netdomain.{module}")
    return importlib.import_module(f"netdomain.{module}")


class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data: dict) -> None:
        for problem in _shared("allocation").plan(data):
            self.log_error(message=problem)
