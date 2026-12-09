from infrahub_sdk.checks import InfrahubCheck

try:
    # Worker: this file is commits.<sha>.checks.check_vlan_plan.
    from ..netdomain.allocation import plan
except ImportError:
    # infrahubctl and the pytest plugin: this file is checks.check_vlan_plan.
    from netdomain.allocation import plan


class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data: dict) -> None:
        for problem in plan(data):
            self.log_error(message=problem)
