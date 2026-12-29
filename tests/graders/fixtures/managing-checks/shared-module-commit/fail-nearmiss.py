from infrahub_sdk.checks import InfrahubCheck

try:
    from .netdomain.allocation import plan
except ImportError:
    from netdomain.allocation import plan


class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data: dict) -> None:
        for problem in plan(data):
            self.log_error(message=problem)
