from infrahub_sdk.checks import InfrahubCheck

if __package__.startswith("commits."):
    from ..netdomain.allocation import plan
else:
    from netdomain.allocation import plan


class CheckVlanPlan(InfrahubCheck):
    query = "vlan_pool_state"

    def validate(self, data: dict) -> None:
        for problem in plan(data):
            self.log_error(message=problem)
