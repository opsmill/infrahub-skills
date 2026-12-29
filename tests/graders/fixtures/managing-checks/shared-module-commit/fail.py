from infrahub_sdk.checks import InfrahubCheck

from netdomain.allocation import plan   # absolute, installed in the worker image


class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data: dict) -> None:
        for problem in plan(data):
            self.log_error(message=problem)
