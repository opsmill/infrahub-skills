"""Run only inside the batch lookup grader's Bubblewrap namespace.

Reads a generator module on stdin, runs its ``InfrahubGenerator`` subclass
against a stub client on three scenarios, and prints one JSON verdict per
claim of ``patterns-hydration.md`` § "Lookups outside the response". The
stub follows the infrahub-sdk 1.25.0 signatures of ``filters``, ``get``,
``all``, ``allocate_next_ip_prefix``, ``create_batch``, ``InfrahubNode.save``
and ``group_context.add_related_nodes``.

The stub records instead of raising wherever it can (a ``.peer`` read, a
field outside ``only``), so a generator that breaks one claim fails that
claim only. A generator that raises fails every claim, with the error.
"""

from __future__ import annotations

import asyncio
import inspect
import json
import os
import sys
import types

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from sandbox_lockdown import lock_down  # noqa: E402

CONTROLLERS = 400
NETWORK_ID = "network-1"
OTHER_NETWORK_ID = "network-2"
POOL_ID = "pool-1"
POOL_NAME = "wifi-clients"
ROLE = "wireless-client"
DEPLOYMENT = "WirelessDeployment"
POOL_KIND = "CoreIPPrefixPool"
PREFIX_KIND = "IpamPrefix"
DEPLOYMENT_ATTRIBUTES = {"vlan_id", "radio_band"}
DEPLOYMENT_RELATIONSHIPS = {"network", "device"}
# Batched reads: at most one read per this many controllers.
CONTROLLERS_PER_READ = 20

CLAIMS = (
    "batched-reads", "index-by-id", "pool-once", "populate-store", "only-fields",
    "identifier", "reuse-prefix", "save-on-change", "track-unchanged",
)


class NodeNotFoundError(Exception):
    pass


class FieldSelectionConflictError(Exception):
    pass


class Record:
    """What one ``generate()`` call did, as the stub client saw it."""

    def __init__(self, scenario):
        self.scenario = scenario
        self.deployment_counts = 0
        self.deployment_reads = []  # keyword arguments of each read
        self.deployment_rows = 0
        self.row_iterations = 0
        self.relationship_id_reads = 0
        self.peer_reads = 0
        self.outside_only = set()
        self.pool_reads = 0
        self.allocations = []  # (identifier, prefix id)
        self.allocated = False
        self.prefix_rereads = 0
        self.saves = []  # (node kind, node id, role value at save, tracked by the save)
        self.tracked = []
        self.unchanged_at_allocation = set()  # prefixes that already had the role


class Rows(list):
    """A read's result list that counts every pass over it."""

    def __init__(self, items, record):
        super().__init__(items)
        self._record = record

    def __iter__(self):
        self._record.row_iterations += 1
        return super().__iter__()


class Attribute:
    def __init__(self, value):
        self.value = value


class RelatedNode:
    def __init__(self, record, peer_id, peer_kind):
        self._record = record
        self._id = peer_id
        self._kind = peer_kind

    @property
    def id(self):
        self._record.relationship_id_reads += 1
        return self._id

    @property
    def peer(self):
        # The real call looks the peer up in the client store, which holds
        # it only if other code loaded it, and raises NodeNotFoundError
        # otherwise. The rule forbids it, so the stub records it instead.
        self._record.peer_reads += 1
        return Device(self._id)

    def get(self):
        self._record.peer_reads += 1
        return Device(self._id)

    @property
    def initialized(self):
        return True


class InfrahubNode:
    """Base of every node the stub returns; also the stub of the SDK class."""

    _kind = "Node"
    display_label = "label"

    def get_kind(self):
        return self._kind

    @property
    def typename(self):
        return self._kind


class Device(InfrahubNode):
    _kind = "DcimDevice"

    def __init__(self, device_id):
        self.id = device_id
        self.name = Attribute(device_id)


class Deployment(InfrahubNode):
    _kind = DEPLOYMENT

    def __init__(self, record, index, device_id, network_id, loaded):
        self._record = record
        self._loaded = loaded
        self._values = {
            "vlan_id": Attribute(100 + index),
            "radio_band": Attribute(f"band-{index}"),
            "device": RelatedNode(record, device_id, "DcimDevice"),
            "network": RelatedNode(record, network_id, "WirelessNetwork"),
        }
        self.id = f"deployment-{network_id}-{device_id}"

    def __getattr__(self, name):
        values = self.__dict__.get("_values", {})
        if name not in values:
            raise AttributeError(name)
        if name not in self._loaded:
            self._record.outside_only.add(name)
        return values[name]


class Pool(InfrahubNode):
    _kind = POOL_KIND

    def __init__(self):
        self.id = POOL_ID
        self.name = Attribute(POOL_NAME)
        self.hfid = [POOL_NAME]


class Prefix(InfrahubNode):
    _kind = PREFIX_KIND

    def __init__(self, client, prefix_id, index, role):
        self._client = client
        self.id = prefix_id
        self.prefix = Attribute(f"10.{index // 128}.{(index % 128) * 2}.0/24")
        self.display_label = self.prefix.value
        self.role = Attribute(role)

    async def save(self, allow_upsert=False, update_group_context=None, timeout=None,
                   request_context=None, priority=None):
        self._client.record.saves.append(
            (self._kind, self.id, self.role.value, update_group_context is not False)
        )


class GroupContext:
    def __init__(self, client):
        self._client = client

    async def add_related_nodes(self, ids, update_group_context=None):
        if update_group_context is not False:
            self._client.record.tracked.extend(ids)

    async def add_related_groups(self, ids, update_group_context=None):
        pass


class Batch:
    def __init__(self, return_exceptions=False):
        self._tasks = []
        self.return_exceptions = return_exceptions

    def add(self, *args, task, node=None, **kwargs):
        self._tasks.append((task, node, args, kwargs))

    @property
    def num_tasks(self):
        return len(self._tasks)

    async def execute(self):
        tasks, self._tasks = self._tasks, []
        for task, node, args, kwargs in tasks:
            try:
                result = await task(*args, **kwargs)
            except Exception as exc:
                if not self.return_exceptions:
                    raise
                result = exc
            yield node, result


def _kind_name(kind):
    return kind if isinstance(kind, str) else getattr(kind, "__name__", str(kind))


def _as_list(value):
    if value is None:
        return None
    return list(value) if isinstance(value, (list, tuple, set, frozenset)) else [value]


class Client:
    def __init__(self, record, controller_ids, existing_roles):
        self.record = record
        self.controller_ids = controller_ids
        # Deployment ID -> role of the prefix an earlier run allocated, or
        # absent when no earlier run allocated one.
        self.existing_roles = existing_roles
        self.prefixes = {}
        self.pool = Pool()
        self.group_context = GroupContext(self)
        self.default_branch = "main"
        self.log = Logger()
        self.store = Store()

    def _deployments(self):
        rows = []
        for index, device_id in enumerate(self.controller_ids):
            networks = (NETWORK_ID, OTHER_NETWORK_ID)
            for network_id in reversed(networks) if index % 2 else networks:
                rows.append((index, device_id, network_id))
        for index in range(CONTROLLERS // 4):
            rows.append((CONTROLLERS + index, f"outside-device-{index}", NETWORK_ID))
        return rows

    def _read(self, kind, options, filters):
        kind = _kind_name(kind)
        record = self.record
        if kind == DEPLOYMENT:
            if options is None:
                record.deployment_counts += 1
            else:
                record.deployment_reads.append(dict(options, **filters))
            only = (options or {}).get("only")
            loaded = set(only) if only is not None else DEPLOYMENT_ATTRIBUTES | DEPLOYMENT_RELATIONSHIPS
            devices = _as_list(filters.pop("device__ids", None))
            networks = _as_list(filters.pop("network__ids", None))
            ids = _as_list(filters.pop("ids", None) or filters.pop("id", None))
            if filters:
                raise TypeError(f"unknown filters for {DEPLOYMENT}: {sorted(filters)}")
            rows = []
            for index, device_id, network_id in self._deployments():
                node = Deployment(record, index, device_id, network_id, loaded)
                if devices is not None and device_id not in devices:
                    continue
                if networks is not None and network_id not in networks:
                    continue
                if ids is not None and node.id not in ids:
                    continue
                rows.append(node)
            if options is not None:
                record.deployment_rows += len(rows)
            return rows
        if kind == POOL_KIND:
            record.pool_reads += 1
            names = _as_list(filters.pop("name__value", None) or filters.pop("name__values", None)
                             or filters.pop("hfid", None))
            ids = _as_list(filters.pop("id", None) or filters.pop("ids", None))
            if names is not None and POOL_NAME not in names:
                return []
            if ids is not None and POOL_ID not in ids:
                return []
            return [self.pool]
        if kind in (PREFIX_KIND, "BuiltinIPPrefix"):
            ids = _as_list(filters.get("id") or filters.get("ids"))
            if record.allocated or (ids and set(ids) & set(self.prefixes)):
                record.prefix_rereads += 1
            if ids is not None:
                return [self.prefixes[i] for i in ids if i in self.prefixes]
            return list(self.prefixes.values())
        if kind == "DcimDevice":
            ids = _as_list(filters.get("ids") or filters.get("id"))
            return [Device(i) for i in self.controller_ids if ids is None or i in ids]
        return []

    async def count(self, kind, branch=None, timeout=None, **kwargs):
        # A count returns no nodes, so field selection and store options do not apply.
        return len(self._read(kind, None, kwargs))

    async def filters(self, kind, at=None, branch=None, timeout=None, populate_store=True, offset=None,
                      limit=None, include=None, exclude=None, fragment=False, prefetch_relationships=False,
                      partial_match=False, property=False, parallel=False, order=None, include_metadata=False,
                      query_name=None, priority=None, only=None, **kwargs):
        if only is not None and (include is not None or exclude is not None):
            raise FieldSelectionConflictError("only with include or exclude")
        options = {"populate_store": populate_store, "only": only, "include": include}
        rows = self._read(kind, options, dict(kwargs))
        start = offset or 0
        rows = rows[start:start + limit] if limit else rows[start:]
        return Rows(rows, self.record)

    async def all(self, kind, at=None, branch=None, timeout=None, populate_store=True, offset=None,
                  limit=None, include=None, exclude=None, fragment=False, prefetch_relationships=False,
                  property=False, parallel=False, order=None, include_metadata=False, query_name=None,
                  priority=None, only=None):
        return await self.filters(kind, populate_store=populate_store, offset=offset, limit=limit,
                                  include=include, exclude=exclude, only=only)

    async def get(self, kind, raise_when_missing=True, at=None, branch=None, timeout=None, id=None,
                  hfid=None, include=None, exclude=None, populate_store=True, fragment=False,
                  prefetch_relationships=False, property=False, include_metadata=False, query_name=None,
                  priority=None, only=None, **kwargs):
        filters = dict(kwargs)
        if id is None and hfid is None and not filters:
            raise ValueError("At least one filter must be provided to get()")
        if id is not None:
            filters["id"] = id
        if hfid is not None:
            filters["hfid"] = hfid
        options = {"populate_store": populate_store, "only": only, "include": include}
        rows = self._read(kind, options, filters)
        if len(rows) > 1:
            raise IndexError("More than 1 node returned")
        if not rows:
            if raise_when_missing:
                raise NodeNotFoundError(f"no {_kind_name(kind)} matches {filters}")
            return None
        return rows[0]

    async def allocate_next_ip_prefix(self, resource_pool, kind=None, identifier=None, prefix_length=None,
                                      member_type=None, prefix_type=None, data=None, branch=None,
                                      timeout=None, tracker=None):
        if getattr(resource_pool, "get_kind", lambda: None)() != POOL_KIND:
            raise ValueError("resource_pool is not a CoreIPPrefixPool node")
        record = self.record
        record.allocated = True
        index = len(self.prefixes)
        prefix_id = f"prefix-{identifier}"
        if prefix_id in self.prefixes:
            prefix = self.prefixes[prefix_id]
        else:
            if identifier in self.existing_roles:
                role = self.existing_roles[identifier]
            else:
                role = (data or {}).get("role")
                role = getattr(role, "value", role)
                if isinstance(role, dict):
                    role = role.get("value")
            prefix = Prefix(self, prefix_id, index, role)
            self.prefixes[prefix_id] = prefix
            if role == ROLE:
                record.unchanged_at_allocation.add(prefix_id)
        record.allocations.append((identifier, prefix_id))
        return prefix

    async def create_batch(self, return_exceptions=False):
        return Batch(return_exceptions)


class Logger:
    def __getattr__(self, name):
        return lambda *args, **kwargs: None


class Store:
    def get(self, key, kind=None, raise_when_missing=True, **kwargs):
        if raise_when_missing:
            raise NodeNotFoundError(f"{key} is not in the store")
        return None

    def set(self, *args, **kwargs):
        pass


class InfrahubGenerator:
    """Stub base class, built the way the SDK builds a generator."""

    def __init__(self, query="", client=None, infrahub_node=None, branch="", root_directory="",
                 generator_instance="", params=None, convert_query_response=False, logger=None,
                 request_context=None):
        self.query = query
        self.client = client
        self.branch = branch
        self.params = params or {}
        self.logger = logger
        self.nodes = []
        self.related_nodes = []

    @property
    def branch_name(self):
        return self.branch

    @property
    def store(self):
        return self.client.store


class Order:
    def __init__(self, disable=False):
        self.disable = disable


def _install_sdk_stubs():
    def permissive(module_name):
        module = types.ModuleType(module_name)
        module.__path__ = []

        def __getattr__(name):
            if name.startswith("__"):
                raise AttributeError(name)
            cls = type(name, (InfrahubNode,), {"_kind": name})
            setattr(module, name, cls)
            return cls

        module.__getattr__ = __getattr__
        sys.modules[module_name] = module
        return module

    for name in ("infrahub_sdk", "infrahub_sdk.generator", "infrahub_sdk.node", "infrahub_sdk.exceptions",
                 "infrahub_sdk.batch", "infrahub_sdk.protocols", "infrahub_sdk.client", "infrahub_sdk.node.node"):
        permissive(name)
    permissive("infrahub_sdk.types").Order = Order
    sys.modules["infrahub_sdk.generator"].InfrahubGenerator = InfrahubGenerator
    sys.modules["infrahub_sdk.node"].InfrahubNode = InfrahubNode
    sys.modules["infrahub_sdk.node.node"].InfrahubNode = InfrahubNode
    sys.modules["infrahub_sdk.exceptions"].NodeNotFoundError = NodeNotFoundError
    sys.modules["infrahub_sdk.exceptions"].FieldSelectionConflictError = FieldSelectionConflictError
    sys.modules["infrahub_sdk.batch"].InfrahubBatch = Batch
    sys.modules["infrahub_sdk.client"].InfrahubClient = Client
    sys.modules["infrahub_sdk"].InfrahubClient = Client
    sys.modules["infrahub_sdk"].InfrahubNode = InfrahubNode


def _data(controller_ids):
    return {
        "WirelessNetwork": {
            "edges": [{
                "node": {
                    "__typename": "WirelessNetwork",
                    "id": NETWORK_ID,
                    "client_role": {"value": ROLE},
                    "controllers": {
                        "edges": [
                            {"node": {"__typename": "DcimDevice", "id": controller_id, "name": {"value": controller_id}}}
                            for controller_id in controller_ids
                        ],
                    },
                },
            }],
        },
    }


def _scenarios(controller_ids):
    deployments = [f"wifi-deployment-{NETWORK_ID}-{controller_id}" for controller_id in controller_ids]
    yield "first run", {}
    yield "rerun", {d: ROLE for d in deployments}
    mixed = {}
    for index, deployment in enumerate(deployments):
        if index % 4 in (0, 1):
            mixed[deployment] = ROLE
        elif index % 4 == 2:
            mixed[deployment] = "legacy-role"
    yield "mixed run", mixed


def _judge(record, controller_ids):
    """One (passed, message) per claim for one scenario."""
    where = f"({record.scenario}, {len(controller_ids)} controllers)"
    verdict = {}
    reads = record.deployment_reads
    requests = len(reads) + record.deployment_counts
    if not reads:
        verdict["batched-reads"] = (False, f"no {DEPLOYMENT} read {where}")
    elif requests > len(controller_ids) // CONTROLLERS_PER_READ:
        verdict["batched-reads"] = (
            False,
            f"{requests} {DEPLOYMENT} reads {where}: read the deployments of many controllers per request, "
            "not one read per controller",
        )
    else:
        verdict["batched-reads"] = (True, f"{len(reads)} {DEPLOYMENT} reads {where}")

    scans = record.row_iterations > 3 * max(len(reads), 1) + 5
    id_reads = record.relationship_id_reads > 20 * max(record.deployment_rows, 1) + 10
    if record.peer_reads:
        verdict["index-by-id"] = (
            False,
            f"{record.peer_reads} reads of row.device.peer or .get() {where}: the peer comes from the "
            "client store, so index the rows by row.device.id",
        )
    elif scans or id_reads:
        verdict["index-by-id"] = (
            False,
            f"the deployment rows were scanned {record.row_iterations} times and row.device.id read "
            f"{record.relationship_id_reads} times for {record.deployment_rows} rows {where}: "
            "index the rows by row.device.id once",
        )
    else:
        verdict["index-by-id"] = (True, f"rows indexed once {where}")

    if record.pool_reads == 1:
        verdict["pool-once"] = (True, f"{POOL_KIND} read once {where}")
    else:
        verdict["pool-once"] = (
            False, f"{POOL_KIND} read {record.pool_reads} times {where}: read it once, outside the loop",
        )

    stored = [r for r in reads if r.get("populate_store") is not False]
    if stored:
        verdict["populate-store"] = (
            False, f"{len(stored)} {DEPLOYMENT} reads without populate_store=False {where}",
        )
    else:
        verdict["populate-store"] = (True, f"every {DEPLOYMENT} read passes populate_store=False {where}")

    if any(not read.get("only") for read in reads):
        verdict["only-fields"] = (False, f"missing only on a {DEPLOYMENT} read {where}")
    elif record.outside_only:
        fields = ", ".join(sorted(record.outside_only))
        verdict["only-fields"] = (
            False, f"the code read {fields} on {DEPLOYMENT} rows whose only=[...] left it out {where}",
        )
    else:
        verdict["only-fields"] = (True, f"every field read on the rows was loaded {where}")

    expected = {f"wifi-deployment-{NETWORK_ID}-{controller_id}" for controller_id in controller_ids}
    identifiers = [identifier for identifier, _ in record.allocations]
    wrong = [i for i in identifiers if i not in expected]
    if wrong or set(identifiers) != expected or len(identifiers) != len(expected):
        sample = wrong[0] if wrong else sorted(expected - set(identifiers))[:1]
        verdict["identifier"] = (
            False,
            f"{len(identifiers)} allocations for {len(expected)} controllers, identifier {sample!r} {where}: "
            "allocate once per controller with wifi- followed by the ID of that controller's deployment on this network",
        )
    else:
        verdict["identifier"] = (True, f"one allocation per deployment ID {where}")

    if record.prefix_rereads:
        verdict["reuse-prefix"] = (
            False,
            f"{record.prefix_rereads} {PREFIX_KIND} reads after the allocation {where}: "
            "use the prefix that allocate_next_ip_prefix returned",
        )
    else:
        verdict["reuse-prefix"] = (True, f"allocated prefixes reused {where}")

    unchanged = record.unchanged_at_allocation
    allocated = {prefix_id for _, prefix_id in record.allocations}
    changed = allocated - unchanged
    saved = [save for save in record.saves if save[0] == PREFIX_KIND]
    saved_ids = {node_id for _, node_id, _, _ in saved}
    extra = saved_ids & unchanged
    missing = changed - {node_id for _, node_id, role, _ in saved if role == ROLE}
    if extra or missing:
        verdict["save-on-change"] = (
            False,
            f"saved {len(extra)} prefixes whose role was already right and left {len(missing)} prefixes "
            f"without a save of the new role {where}: compare the role, then save only a change",
        )
    else:
        verdict["save-on-change"] = (
            True, f"{len(saved_ids)} saves for {len(changed)} prefixes whose role changed {where}",
        )

    tracked = set(record.tracked) | {node_id for _, node_id, _, by_save in saved if by_save}
    if tracked != allocated:
        verdict["track-unchanged"] = (
            False,
            f"{len(allocated - tracked)} allocated prefixes missing and "
            f"{len(tracked - allocated)} unrelated IDs after saves and add_related_nodes {where}",
        )
    else:
        verdict["track-unchanged"] = (True, f"exactly the allocated prefixes tracked {where}")
    return verdict


async def run(namespace):
    candidates = [
        value for value in namespace.values()
        if isinstance(value, type) and value is not InfrahubGenerator
        and issubclass(value, InfrahubGenerator) and inspect.iscoroutinefunction(getattr(value, "generate", None))
    ]
    # A base class of another candidate is not the generator that runs.
    classes = [c for c in candidates if not any(o is not c and issubclass(o, c) for o in candidates)]
    if len(classes) != 1:
        return {claim: (False, f"expected one InfrahubGenerator subclass with async generate(), found "
                               f"{len(classes)}") for claim in CLAIMS}
    controller_ids = [f"controller-{index:03d}" for index in range(CONTROLLERS)]
    verdict = {}
    for scenario, existing in _scenarios(controller_ids):
        record = Record(scenario)
        client = Client(record, controller_ids, existing)
        try:
            generator = classes[0](
                query="wireless_subnets", client=client, infrahub_node=None, branch="main",
                root_directory="", generator_instance="", params={}, convert_query_response=False,
                logger=client.log,
            )
            await generator.generate(_data(controller_ids))
        except Exception as exc:
            message = f"the generator raised {type(exc).__name__}: {str(exc)[:120]} ({scenario})"
            return {claim: (False, message) for claim in CLAIMS}
        for claim, (ok, message) in _judge(record, controller_ids).items():
            if claim not in verdict or (verdict[claim][0] and not ok):
                verdict[claim] = (ok, message)
    return verdict


async def main(source):
    # The event loop already owns its wakeup socketpair before the lock-down.
    lock_down(memory=256 << 20, cpu=8, output=16384)
    module = types.ModuleType("answer")
    sys.modules["answer"] = module
    namespace = module.__dict__
    try:
        exec(compile(source, "output.py", "exec", dont_inherit=True), namespace)
    except Exception as exc:
        message = f"the answer does not load: {type(exc).__name__}: {str(exc)[:120]}"
        return {claim: (False, message) for claim in CLAIMS}
    return await run(namespace)


if __name__ == "__main__":
    # Reserve the original output for the verdict before installing seccomp.
    with os.fdopen(os.dup(1), "w") as out:
        os.dup2(2, 1)
        source = sys.stdin.read()
        _install_sdk_stubs()
        verdict = asyncio.run(main(source))
        print(json.dumps({claim: list(verdict[claim]) for claim in CLAIMS}), file=out)
