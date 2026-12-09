#!/usr/bin/env python3
"""Export device and module types from a live NetBox into library YAML.

``netbox_to_infrahub_templates.py`` reads the netbox-community
``devicetype-library`` file format. A running NetBox holds the same
information in its database, shaped for its REST API instead, so the two do
not meet without a step in between. This is that step: it reads a live
instance and writes files the converter accepts.

The two together give the full path from a running NetBox to Infrahub
object templates::

    netbox_export_device_types.py --url ... --output-dir ./device-types
    netbox_to_infrahub_templates.py ./device-types --mapping ... --output-dir ./generated

This is **not** a sync. It is a one-way snapshot into files you can read,
diff, and keep. Continuous replication between a live NetBox and Infrahub is
infrahub-sync, a separate product.

Reading through pynetbox
------------------------
The official client handles pagination and auth, and tracks the API as it
changes across NetBox versions. Fields are read as **attributes**, not via
``Record.serialize()``: serialising flattens a related object to its primary
key, so an outlet's ``power_port`` would become ``16`` where the library
format needs the port's name.

What it does not hand you is resilience. ``pynetbox.api()`` builds a bare
``requests.Session`` and mounts no adapter, so the default is ``Retry(0)``
and there is no timeout at all. A full ``--in-use`` export runs to roughly a
thousand requests, and one dropped connection anywhere in that sequence would
abort the lot. Both are wired in below: see ``_mount_retries`` and the
timeout wrapper in ``NetBoxSource.__init__``.

Everything downstream of the client works on plain mappings or pynetbox
records interchangeably (see ``field``), which keeps the reshaping testable
without a server while leaving the live path on the real client.

Shape differences this has to reconcile
---------------------------------------
The REST API is not the library format, and four differences matter:

* Choice fields serialize as ``{"value": ..., "label": ...}``. The library
  wants the bare value, so every choice is unwrapped.
* Decimals (``weight``, ``u_height``) may arrive as strings. They are
  coerced back to numbers.
* Related objects are nested documents. ``manufacturer`` becomes its name.
* Front/rear port mappings are a many-to-many carrying positions on both
  ends, keyed by primary key. They are resolved back to port *names* and
  emitted as the library's ``port-mappings`` list. That many-to-many is
  NetBox 4.5; before it a front port carried a single ``rear_port`` and no
  ``positions`` of its own. Both shapes are read, and the report says which
  one was found, because reading only the newer one drops every mapping on
  an older instance without saying so.

Anything the API reports that has no place in the library format is counted
and named at the end, on the same principle as the converter's coverage
report: a silent omission is worse than a stated one.

Usage
-----
::

    # asks for the API token at the keyboard, so run it in a terminal
    python netbox_export_device_types.py \\
        --url https://netbox.example.com \\
        --output-dir ./device-types

    # no terminal (cron, CI): pipe the token in
    python netbox_export_device_types.py --url ... --token-stdin \\
        --output-dir ./device-types < ~/.netbox-token

    # only types with at least one device or module, usually what you want
    python netbox_export_device_types.py --url ... --in-use --output-dir ./device-types

    # a single vendor, plus the module types that go in them
    python netbox_export_device_types.py --url ... \\
        --manufacturer arista --module-types --output-dir ./netbox-export

Exit codes
----------
0
    Export completed.
1
    Configuration, network, or authentication failure.
2
    Nothing matched the given filters.
"""

from __future__ import annotations

import argparse
import getpass
import shutil
import sys
import tempfile
import urllib.parse
import warnings
from collections.abc import Iterable, Iterator
from pathlib import Path
from typing import Any, Protocol

try:
    import yaml
except ImportError:  # pragma: no cover - environment guard
    print("PyYAML is required: pip install pyyaml", file=sys.stderr)
    sys.exit(1)


# --------------------------------------------------------------------------
# NetBox API constants
# --------------------------------------------------------------------------

DEVICE_TYPES = "dcim.device_types"
MODULE_TYPES = "dcim.module_types"

#: The release that reshaped front ports. 4.5 replaced the singular
#: ``rear_port`` / ``rear_port_position`` fields with a ``rear_ports`` list of
#: mappings and gave front ports their own ``positions`` count. Both shapes
#: are read, so this works either side of it; the export report names which
#: one the instance spoke.
NETBOX_PORT_MAPPING_VERSION = "4.5"

#: NetBox component-template endpoints, paired with the devicetype-library
#: list each one becomes. Order matches the library's own field order so the
#: emitted files read like the published ones.
DEVICE_COMPONENTS: tuple[tuple[str, str], ...] = (
    ("dcim.console_port_templates", "console-ports"),
    ("dcim.console_server_port_templates", "console-server-ports"),
    ("dcim.power_port_templates", "power-ports"),
    ("dcim.power_outlet_templates", "power-outlets"),
    ("dcim.interface_templates", "interfaces"),
    ("dcim.front_port_templates", "front-ports"),
    ("dcim.rear_port_templates", "rear-ports"),
    ("dcim.module_bay_templates", "module-bays"),
    ("dcim.device_bay_templates", "device-bays"),
    ("dcim.inventory_item_templates", "inventory-items"),
)

#: A module type has no bays of its own to fill, and no device bays.
MODULE_COMPONENT_LISTS = frozenset(
    {
        "console-ports",
        "console-server-ports",
        "power-ports",
        "power-outlets",
        "interfaces",
        "front-ports",
        "rear-ports",
        "module-bays",
    }
)

#: Per library list, the entry fields to carry and in what order. Taken from
#: the devicetype-library JSON schema (``schema/components.json``); anything
#: outside this is reported rather than invented.
COMPONENT_FIELDS: dict[str, tuple[str, ...]] = {
    "console-ports": ("name", "label", "type", "description"),
    "console-server-ports": ("name", "label", "type", "description"),
    "power-ports": (
        "name",
        "label",
        "type",
        "maximum_draw",
        "allocated_draw",
        "description",
    ),
    "power-outlets": ("name", "label", "type", "power_port", "feed_leg", "description"),
    "interfaces": (
        "name",
        "label",
        "type",
        "enabled",
        "mgmt_only",
        "description",
        "bridge",
        "poe_mode",
        "poe_type",
        "rf_role",
    ),
    "front-ports": ("name", "label", "type", "color", "positions", "description"),
    "rear-ports": ("name", "label", "type", "color", "positions", "description"),
    "module-bays": ("name", "label", "position", "description"),
    "device-bays": ("name", "label", "description"),
    "inventory-items": ("name", "label", "manufacturer", "part_id", "description"),
}

#: Device-type fields carried to the library format, in the library's order.
DEVICE_TYPE_FIELDS: tuple[str, ...] = (
    "manufacturer",
    "model",
    "slug",
    "part_number",
    "u_height",
    "is_full_depth",
    "airflow",
    "weight",
    "weight_unit",
    "subdevice_role",
    # front_image / rear_image are deliberately absent. NetBox returns a URL
    # to the uploaded elevation image; the library schema types both as
    # booleans meaning "an image file sits beside this YAML in the repo".
    # Carrying the URL writes a string where a boolean belongs, and writing
    # `true` instead would assert a file this export does not produce. They
    # are reported as uncarried, like any other field with no home.
    "description",
    "comments",
)

#: Module types carry no slug and no rack geometry.
MODULE_TYPE_FIELDS: tuple[str, ...] = (
    "manufacturer",
    "model",
    "part_number",
    "airflow",
    "weight",
    "weight_unit",
    "description",
    "comments",
)

#: Fields the devicetype-library schema requires, per list. A NetBox object
#: can legitimately lack these — a power port with no type is valid in NetBox
#: and invalid in the library — so they are reported, never invented.
REQUIRED_COMPONENT_FIELDS: dict[str, tuple[str, ...]] = {
    "console-ports": ("name", "type"),
    "console-server-ports": ("name", "type"),
    "power-ports": ("name", "type"),
    "power-outlets": ("name", "type"),
    "interfaces": ("name", "type"),
    "front-ports": ("name", "type", "positions"),
    "rear-ports": ("name", "type", "positions"),
    "module-bays": ("name", "position"),
    "device-bays": ("name",),
    "inventory-items": ("name",),
}

#: Top-level fields the library schema requires of a device type.
REQUIRED_DEVICE_TYPE_FIELDS: tuple[str, ...] = (
    "manufacturer",
    "model",
    "slug",
    "u_height",
    "is_full_depth",
)

#: Fields the library schema requires of a module type.
REQUIRED_MODULE_TYPE_FIELDS: tuple[str, ...] = ("manufacturer", "model")

#: The module-type profiles the library format accepts: its `profile` field is
#: an enum of NetBox's built-in profile names. A custom profile cannot be
#: written without making the file invalid, so it is reported instead.
LIBRARY_MODULE_PROFILES = frozenset(
    {"CPU", "Fan", "GPU", "Hard disk", "Memory", "Power supply", "Expansion card"}
)

#: Fields that are numeric in the library format. NetBox may serialize a
#: DecimalField as a string, which YAML would then quote.
NUMERIC_FIELDS = frozenset(
    {"u_height", "weight", "maximum_draw", "allocated_draw", "positions"}
)

#: How many object ids to request per component-template call. NetBox accepts
#: a repeated ``device_type_id``, so components for many device types come
#: back in one round trip; the cap keeps the URL inside the 2048 characters
#: some proxies still enforce.
#:
#: This makes a *full* export chatty: 11,500 device types is ~230 batches
#: across ten endpoints, so roughly 2,300 calls. Dropping the filter would
#: make it ten calls plus pagination, but then every component in the
#: instance is fetched even when exporting a handful of device types, and
#: choosing between the two needs a heuristic that is wrong somewhere. The
#: filtered path is predictable and is the one ``--in-use`` puts you on,
#: which is the recommended way to run this.
ID_BATCH = 50


class NoMatch(Exception):
    """The filters selected nothing in this NetBox: exit 2, not a failure."""


class ExportError(Exception):
    """Raised when the export cannot proceed."""


# --------------------------------------------------------------------------
# NetBox access
# --------------------------------------------------------------------------


class Source(Protocol):
    """The reading surface this exporter needs from NetBox.

    Narrowing pynetbox to one method keeps the export logic testable against
    canned data: a test supplies mappings, the live path supplies pynetbox
    records, and everything downstream reads both through ``field``.
    """

    def records(self, endpoint: str, **filters: Any) -> Iterable[Any]:
        """Return every object at ``endpoint`` matching ``filters``."""
        ...  # pragma: no cover - protocol


#: Statuses worth trying again. A 429 is NetBox rate-limiting and says so; the
#: 5xx three are the shapes a reverse proxy in front of it produces while the
#: application restarts or a worker is briefly gone. Deliberately no 500, which
#: is an application error that will answer the same way next time, and no 4xx
#: other than 429, which the failure classifier reports rather than retries.
RETRY_STATUSES: tuple[int, ...] = (429, 502, 503, 504)

#: Attempts after the first. A full ``--in-use`` export is on the order of a
#: thousand requests, so a blip anywhere in the sequence would otherwise take
#: the whole run down.
RETRY_ATTEMPTS = 3

#: urllib3 waits ``factor * (2 ** (attempt - 1))`` seconds, so 0.5 gives
#: 0.5s, 1s, 2s: long enough to outlast a restart, short enough that a
#: genuinely dead instance still fails while somebody is watching.
RETRY_BACKOFF = 0.5

#: Ceiling on a single ``Retry-After`` sleep. Honouring the header is the
#: point of retrying a 429 at all, but honouring it without a bound is how a
#: proxy in maintenance returning ``Retry-After: 3600`` turns a failed export
#: into a three-hour hang. urllib3 grew a 6-hour default cap in 2.6.3, which
#: is both too generous to help here and too new to rely on: ``requests``
#: still allows ``urllib3>=1.26``, where an hour-long header is slept in full
#: and the ``retry_after_max`` argument does not exist. Capping it here works
#: on every version either of them allows.
RETRY_AFTER_CAP = 30.0


def _bounded_retry_class() -> Any:
    """Build the ``Retry`` subclass, imported lazily like the rest of the client."""
    from urllib3.exceptions import ReadTimeoutError
    from urllib3.util.retry import Retry

    class BoundedRetry(Retry):
        """``Retry`` bounded in wall-clock terms, and narrowed to real stalls.

        Two overrides, for the two ways the stock policy overshoots here.
        """

        def get_retry_after(self, response: Any) -> float | None:
            requested = super().get_retry_after(response)
            if requested is None:
                return None
            return min(requested, RETRY_AFTER_CAP)

        def _is_read_error(self, err: Exception) -> bool:
            """Count only a stalled read, not a dropped connection.

            urllib3 classifies ``ProtocolError`` as a read error alongside
            ``ReadTimeoutError``, on the reasoning that the server may have
            begun processing. For a pooled connection the server closed
            between requests, which is a ``RemoteDisconnected``, nothing was
            processed and nothing is re-sent by trying again. Leaving them
            together means ``read=0`` switches off the retry this adapter
            exists for.
            """
            return isinstance(err, ReadTimeoutError)

    return BoundedRetry


def _build_retry() -> Any:
    """Build the retry policy, bounded in wall-clock terms.

    Returns:
        A ``Retry`` whose sleeps total at most
        ``RETRY_ATTEMPTS * RETRY_AFTER_CAP`` seconds, rather than running for
        as long as a server asks. That bounds the waiting, not the request:
        each of the ``RETRY_ATTEMPTS + 1`` attempts can also take up to
        ``--timeout``, so one request's worst case is about
        ``(RETRY_ATTEMPTS + 1) * timeout + RETRY_ATTEMPTS * RETRY_AFTER_CAP``,
        4 x ``--timeout`` + 90 seconds with the defaults.
    """
    return _bounded_retry_class()(
        total=RETRY_ATTEMPTS,
        # A read timeout means NetBox took the request and is still working on
        # it. Re-sending adds a second copy of a query that is already too
        # slow, to an instance already struggling, and multiplies --timeout by
        # the attempt count while it does so. Surface it instead: the export
        # names the endpoint, and --timeout is the dial for it. Narrowed by
        # _is_read_error above, so dropped connections still fall back to
        # total.
        read=0,
        backoff_factor=RETRY_BACKOFF,
        status_forcelist=RETRY_STATUSES,
        allowed_methods=frozenset(["GET"]),
        raise_on_status=False,
        respect_retry_after_header=True,
    )


def _mount_retries(session: Any) -> None:
    """Give the session bounded retries on transient failures.

    pynetbox builds a bare ``requests.Session`` and mounts nothing, so its
    adapters carry ``Retry(total=0)`` and a single dropped connection aborts
    an export of a thousand-odd requests. Only GET is retried, which is all
    this exporter issues, and only the statuses above.

    Args:
        session: The ``requests.Session`` pynetbox created.
    """
    from requests.adapters import HTTPAdapter

    retry = _build_retry()
    adapter = HTTPAdapter(max_retries=retry)
    session.mount("http://", adapter)
    session.mount("https://", adapter)


class NetBoxSource:
    """Reads a live NetBox through pynetbox.

    Args:
        url: Base URL of the instance, without ``/api``.
        token: API token.
        verify: Whether to verify TLS certificates.
        timeout: Per-request timeout in seconds.
    """

    #: Endpoints absent from this NetBox, reported once rather than per call.
    missing_endpoints: set[str]

    def __init__(self, url: str, token: str, *, verify: bool = True, timeout: float = 30.0):
        try:
            import pynetbox
        except ImportError as exc:  # pragma: no cover - environment guard
            raise ExportError("pynetbox is required: pip install pynetbox") from exc

        self._api = pynetbox.api(url.rstrip("/"), token=token)
        session = self._api.http_session
        session.verify = verify
        _mount_retries(session)
        # pynetbox has no timeout setting of its own, so wrap the session's
        # request method. Without this --timeout parses and does nothing, and
        # a NetBox that accepts the connection then stalls hangs the export.
        original = session.request

        def _with_timeout(method: str, url_: str, **kwargs: Any) -> Any:
            kwargs.setdefault("timeout", timeout)
            return original(method, url_, **kwargs)

        session.request = _with_timeout  # type: ignore[method-assign]
        self._timeout = timeout
        self._url = url
        self.missing_endpoints = set()
        self._reached = False

    def records(self, endpoint: str, **filters: Any) -> Iterator[Any]:
        """Yield every record at ``endpoint``, following pagination.

        Args:
            endpoint: Dotted pynetbox endpoint, e.g. ``dcim.device_types``.
            **filters: Query filters. A list value becomes a repeated
                parameter, which is how one call covers many parent ids.

        Yields:
            pynetbox records.

        Raises:
            ExportError: With a message naming the likely cause, since a bare
                pynetbox traceback rarely says whether the token, the URL or
                the network is at fault. An endpoint this NetBox does not have
                is recorded and skipped instead: component endpoints come and
                go across NetBox versions, and losing one list is not a reason
                to lose the whole export.
        """
        app, name = endpoint.split(".", 1)
        yielded = 0
        try:
            source = getattr(getattr(self._api, app), name)
            for record in source.filter(**filters) if filters else source.all():
                self._reached = True
                yielded += 1
                yield record
        except Exception as exc:  # noqa: BLE001 - re-raised with context below
            # A 404 is ambiguous three ways, and the two flags separate them.
            # Nothing has answered at all: --url is wrong, so fail loudly
            # rather than export nothing. Something answered but not this
            # endpoint: this NetBox does not have it, which is survivable.
            # This endpoint answered and then 404ed part-way through its
            # pages: that is a real failure, and swallowing it would return a
            # silently truncated list, so it has to be raised.
            if self._is_missing_endpoint(exc) and self._reached and not yielded:
                self.missing_endpoints.add(endpoint)
                return
            rejected = self._rejected_filter(exc)
            if rejected:
                raise NoMatch(rejected) from exc
            raise ExportError(self._explain(exc, endpoint)) from exc
        self._reached = True

    @staticmethod
    def _status(exc: Exception) -> int | None:
        """The HTTP status behind a pynetbox error, when there is one.

        pynetbox's ``RequestError`` keeps the response on ``.req``, so the
        status is available as a number. Reading it from the message text
        instead means matching a three-digit string against a line that also
        contains the URL, and a NetBox on port 8403 or an id of 404 then gets
        diagnosed as something it is not.
        """
        return getattr(getattr(exc, "req", None), "status_code", None)

    @classmethod
    def _rejected_filter(cls, exc: Exception) -> str | None:
        """Name the filter NetBox refused, when that is what a 400 says.

        NetBox validates a filter value against its choices and answers 400,
        keyed by the field, rather than returning an empty list. An unknown
        ``--manufacturer`` therefore matched nothing, which is exit 2, but
        surfaced as a generic read failure with NetBox's raw body.
        """
        if cls._status(exc) != 400:
            return None
        try:
            body = exc.req.json()  # type: ignore[attr-defined]
        except (AttributeError, ValueError):
            return None
        if not isinstance(body, dict):
            return None
        refused = [
            f"--{name}: {' '.join(map(str, body[name]))}"
            for name in FILTER_FLAGS
            if isinstance(body.get(name), list)
        ]
        return "; ".join(refused) or None

    @classmethod
    def _is_missing_endpoint(cls, exc: Exception) -> bool:
        """True when the failure is 'this NetBox has no such endpoint'."""
        status = cls._status(exc)
        if status is not None:
            return status == 404
        return "could not be found" in str(exc)

    def _explain(self, exc: Exception, endpoint: str) -> str:
        """Turn a client or transport error into something actionable."""
        text = str(exc)
        status = self._status(exc)
        rejected = status in (401, 403) if status is not None else "Invalid token" in text
        if rejected:
            return (
                f"NetBox rejected the token. Check that it is valid and "
                f"grants read access to {endpoint.split('.', 1)[0]}."
            )
        if self._is_missing_endpoint(exc):
            # Reached only before anything has answered, so the endpoint being
            # absent is far less likely than --url being wrong.
            return (
                f"{self._url} returned 404 for {endpoint}. Is --url the base URL of the "
                "instance, without a trailing /api? pynetbox appends that itself."
            )
        if "SSLError" in type(exc).__name__ or "certificate" in text.lower():
            return f"TLS verification failed for {self._url}. Pass --insecure for a self-signed cert."
        return f"Reading {endpoint} from {self._url} failed: {text}"


# --------------------------------------------------------------------------
# Value reshaping
# --------------------------------------------------------------------------


def field(obj: Any, name: str) -> Any:
    """Read one field from a mapping or a pynetbox record.

    pynetbox exposes fields as attributes; canned test data is mappings.
    Reading both the same way is what lets every function below be tested
    without a server while running against the real client in production.

    Reads a record's ``__dict__`` rather than using ``getattr``. This is not
    style: pynetbox's ``Record.__getattr__`` calls ``full_details()`` for any
    attribute the record does not already hold, which is an HTTP GET. Since
    ``unwrap`` probes ``value`` before ``name``, a bare ``getattr`` fires one
    request per nested object — thousands of them across a real catalogue,
    against a customer's production NetBox, to learn nothing.

    Args:
        obj: A mapping or a pynetbox record.
        name: The field to read.

    Returns:
        The field's value, or ``None`` when it is absent.
    """
    if isinstance(obj, dict):
        return obj.get(name)
    try:
        return vars(obj).get(name)
    except TypeError:  # objects without __dict__, e.g. slots
        return getattr(obj, name, None)


def unwrap(value: Any) -> Any:
    """Reduce a NetBox value to its library-format equivalent.

    Choice fields carry ``value`` and ``label``; related objects carry a
    ``name``. The library format wants the bare choice value and the related
    object's name, so the first of those that is present wins.

    Note that pynetbox's own ``Record.serialize()`` is not usable here: it
    flattens a related object to its primary key, so a power outlet's
    ``power_port`` would become ``16`` where the library needs ``"Input"``.

    Args:
        value: A raw value from NetBox.

    Returns:
        The unwrapped value, or the input when nothing needs unwrapping.
    """
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    for key in ("value", "name", "slug"):
        found = field(value, key)
        if found is not None:
            return found
    return value


def as_number(value: Any) -> Any:
    """Coerce a NetBox decimal-as-string back to a number.

    Args:
        value: A raw value from the API.

    Returns:
        An ``int`` where the value is integral, a ``float`` where it is not,
        and the input unchanged when it is not numeric at all.
    """
    if isinstance(value, bool) or value is None:
        return value
    try:
        number = float(value)
    except (TypeError, ValueError):
        return value
    return int(number) if number.is_integer() else number


def is_present(value: Any) -> bool:
    """Return True for a value worth writing.

    The library format omits fields rather than carrying nulls or empty
    strings, so an absent NetBox value must not become ``field: null``.
    Booleans and zero are kept: ``is_full_depth: false`` and
    ``u_height: 0`` are both meaningful.
    """
    if value is None:
        return False
    if isinstance(value, str):
        return bool(value.strip())
    if isinstance(value, (list, dict)):
        return bool(value)
    return True


def carry_fields(source: dict[str, Any], fields: tuple[str, ...]) -> dict[str, Any]:
    """Copy the named fields out of an API object, cleaned and in order.

    Args:
        source: One object from the API.
        fields: Field names to carry, in output order.

    Returns:
        The cleaned subset, with absent values omitted entirely.
    """
    carried: dict[str, Any] = {}
    for name in fields:
        value = unwrap(field(source, name))
        if name in NUMERIC_FIELDS:
            value = as_number(value)
        if is_present(value):
            carried[name] = value
    return carried


#: Keys that carry no device-type data: NetBox's own identity, timestamps,
#: hyperlinks and custom-field bag, plus the attributes pynetbox hangs on its
#: ``Record`` objects. Leaving these out of the library file is not a loss, so
#: they are not reported as one. The reverse counts NetBox computes
#: (``device_count``, ``*_template_count``) are filtered by suffix.
NETBOX_PLUMBING_FIELDS = frozenset(
    {
        "id",
        "url",
        "display",
        "display_url",
        "created",
        "last_updated",
        "notes_url",
        "custom_fields",
        "custom_field_data",
        # The parent back-reference on a component template. The library
        # format expresses it by which file the component sits in, so it is
        # carried structurally rather than lost.
        "device_type",
        "module_type",
        # pynetbox's own, which arrive through vars() alongside the real ones.
        "api",
        "default_ret",
        "endpoint",
        "has_details",
    }
)


def _field_names(source: Any) -> list[str]:
    """Every field name an API object carries, mapping or pynetbox record."""
    if isinstance(source, dict):
        return list(source)
    try:
        return list(vars(source))
    except TypeError:  # pragma: no cover - objects without __dict__
        return []


#: Fields the library format has no home for, at the value NetBox assigns when
#: nothing is set. Leaving a default out of the file loses nothing, because
#: NetBox assigns it again when the file is imported, so naming it as lost is
#: noise: on a clean NetBox 4.7 export these were every one of 620 notes.
#: A non-default value is still reported.
NETBOX_DEFAULTS: dict[str, Any] = {
    "exclude_from_utilization": False,
    "enabled": True,
}


#: The front-to-rear link, as each side of it serializes. A front port carries
#: it as ``rear_ports`` (4.5) or ``rear_port`` / ``rear_port_position``
#: (before), and since 4.5 a rear port carries the reverse as ``front_ports``.
#: None of it lands on the port entry, because the library format carries the
#: link once, as the separate ``port-mappings`` list.
PORT_LINK_FIELDS: dict[str, frozenset[str]] = {
    "front-ports": frozenset({"rear_ports", "rear_port", "rear_port_position"}),
    "rear-ports": frozenset({"front_ports"}),
}


def unmapped_fields(
    source: Any, carried: dict[str, Any], exclude: frozenset[str] = frozenset()
) -> list[str]:
    """Names NetBox populated that the library format has nowhere to put.

    The export already reports a field the library requires and NetBox left
    unset. This is the mirror: a field NetBox holds that the library format
    does not define, which otherwise vanishes between the two formats with
    nothing said. ``default_platform``, ``cooling_method``, ``end_of_life``
    and ``tags`` all reach a real instance this way.

    Only populated fields count, and a field at its NetBox default does not
    (see ``NETBOX_DEFAULTS``). Reporting every null or default NetBox sends
    would bury the real losses in noise.

    Args:
        source: One object from the API.
        carried: The fields that did make it into the document.
        exclude: Fields carried somewhere other than this entry, so not lost.

    Returns:
        Sorted field names, empty when nothing was lost.
    """
    lost = []
    for name in _field_names(source):
        if name in carried or name in NETBOX_PLUMBING_FIELDS or name in exclude:
            continue
        if name.startswith("_") or name.endswith("_count"):
            continue
        value = unwrap(field(source, name))
        if name in NETBOX_DEFAULTS and value == NETBOX_DEFAULTS[name]:
            continue
        if is_present(value):
            lost.append(name)
    return sorted(lost)


def rear_port_links(front: Any) -> list[Any]:
    """Return one front port's rear-port links, whichever shape NetBox used.

    NetBox 4.5 replaced ``FrontPortTemplate.rear_port`` and
    ``rear_port_position`` with a ``rear_ports`` list of mappings, so a front
    port can now serve several rear-port positions. Reading only the new
    shape loses every mapping on 4.4 and earlier, silently: the field is
    simply absent, so the export would claim nothing was mapped.

    Args:
        front: A raw front-port template object.

    Returns:
        Mapping objects in the 4.5 shape. The pre-4.5 fields are normalised
        into that shape, which is exact rather than assumed: a front port
        held one rear-port link, at position 1, by construction.
    """
    modern = field(front, "rear_ports")
    if modern is not None:
        return list(modern)
    legacy = field(front, "rear_port")
    if legacy is None:
        return []
    return [
        {
            "position": 1,
            "rear_port": legacy,
            "rear_port_position": field(front, "rear_port_position"),
        }
    ]


def uses_legacy_port_shape(front_ports: list[Any]) -> bool:
    """Whether these front ports came from a NetBox older than 4.5.

    Told apart by shape rather than by asking the server its version: the
    field that moved is the one being read, so its absence is the direct
    evidence, and an instance mid-upgrade cannot report one thing and
    serialize another.

    Args:
        front_ports: Raw front-port template objects.

    Returns:
        ``True`` when any front port carries the pre-4.5 singular field.
    """
    return any(
        field(front, "rear_ports") is None and field(front, "rear_port") is not None
        for front in front_ports
    )


def port_mappings(
    front_ports: list[dict[str, Any]], rear_ports: list[dict[str, Any]]
) -> list[dict]:
    """Resolve front/rear port mappings from primary keys to names.

    NetBox models the mapping as a many-to-many carrying a position on each
    end and referencing the rear port by id. The library format names both
    ports instead, so the rear ports have to be indexed by id first.

    Args:
        front_ports: Raw front-port template objects.
        rear_ports: Raw rear-port template objects.

    Returns:
        The library's ``port-mappings`` entries, ordered by front port then
        position. Empty when nothing is mapped.
    """
    by_id = {field(rear, "id"): field(rear, "name") for rear in rear_ports}
    mappings: list[dict[str, Any]] = []
    for front in front_ports:
        for mapping in rear_port_links(front):
            rear_ref = field(mapping, "rear_port")
            rear_name = by_id.get(field(rear_ref, "id") if not isinstance(rear_ref, int) else rear_ref)
            if rear_name is None:
                continue
            mappings.append(
                {
                    "front_port": field(front, "name"),
                    "front_port_position": as_number(field(mapping, "position")),
                    "rear_port": rear_name,
                    "rear_port_position": as_number(field(mapping, "rear_port_position")),
                }
            )
    return mappings


# --------------------------------------------------------------------------
# Document assembly
# --------------------------------------------------------------------------


def carry_components(
    document: dict[str, Any],
    components: dict[str, list[dict[str, Any]]],
    *,
    is_module: bool,
) -> list[str]:
    """Add each component list to the document, in the library's own order.

    Args:
        document: The document being assembled, modified in place.
        components: Component-template objects, keyed by library list name.
        is_module: Whether this is a module type, which allows fewer lists.

    Returns:
        Notes for lists the target format cannot hold and entries missing a
        field its schema requires.
    """
    allowed = (
        MODULE_COMPONENT_LISTS if is_module else {name for _, name in DEVICE_COMPONENTS}
    )
    notes: list[str] = []
    for _, list_name in DEVICE_COMPONENTS:
        entries = components.get(list_name) or []
        if not entries:
            continue
        if list_name not in allowed:
            notes.append(f"{list_name} ({len(entries)}) — not valid on a module type")
            continue
        carried = [carry_fields(e, COMPONENT_FIELDS[list_name]) for e in entries]
        if list_name == "front-ports":
            notes.extend(back_fill_legacy_front_ports(entries, carried))
        document[list_name] = carried
        notes.extend(missing_required(carried, list_name))
        exclude = PORT_LINK_FIELDS.get(list_name, frozenset())
        lost: set[str] = set()
        for raw, kept in zip(entries, carried):
            lost.update(unmapped_fields(raw, kept, exclude))
        if lost:
            notes.append(
                f"{list_name}: NetBox holds {', '.join(sorted(lost))}, which the "
                "library format has no field for"
            )
    return notes


def build_document(
    source: dict[str, Any],
    components: dict[str, list[dict[str, Any]]],
    *,
    is_module: bool,
) -> tuple[dict[str, Any], list[str]]:
    """Assemble one devicetype-library document.

    Args:
        source: The device-type or module-type object from the API.
        components: Component-template objects, keyed by library list name.
        is_module: Whether this is a module type.

    Returns:
        ``(document, notes)``. ``notes`` names anything the API reported that
        the library format has no field for.
    """
    fields = MODULE_TYPE_FIELDS if is_module else DEVICE_TYPE_FIELDS
    document = carry_fields(source, fields)
    notes: list[str] = []
    carried_elsewhere: frozenset[str] = frozenset()
    if is_module:
        carried_elsewhere, profile_notes = carry_module_profile(source, document)
        notes.extend(profile_notes)
    notes.extend(carry_components(document, components, is_module=is_module))

    mappings = port_mappings(
        components.get("front-ports") or [], components.get("rear-ports") or []
    )
    if mappings:
        document["port-mappings"] = mappings

    lost = unmapped_fields(source, document, carried_elsewhere)
    if lost:
        notes.append(
            f"NetBox holds {', '.join(lost)}, which the library format has no "
            "field for"
        )
    required = (
        REQUIRED_MODULE_TYPE_FIELDS if is_module else REQUIRED_DEVICE_TYPE_FIELDS
    )
    absent = [f for f in required if f not in document]
    if absent:
        notes.append(
            f"unset in NetBox but required by the library schema: {', '.join(absent)}"
        )
    return document, notes


def carry_module_profile(
    source: Any, document: dict[str, Any]
) -> tuple[frozenset[str], list[str]]:
    """Carry a module type's profile and its attribute data (NetBox 4.3+).

    NetBox sends the profile as a nested object and the data as
    ``attributes``; the library format names them ``profile`` and
    ``attribute_data``. The data is copied whole rather than through
    ``unwrap``: pynetbox turns ``attributes`` into a ``Record``, and ``unwrap``
    collapses a record to its ``name``, which for a profile with a ``name``
    attribute would have replaced the whole object with one string.

    Args:
        source: The module-type object from the API.
        document: The document being assembled, modified in place.

    Returns:
        ``(carried, notes)``: the API field names now carried, so they are not
        reported as lost, and a note for a profile the library cannot hold.
    """
    profile = unwrap(field(source, "profile"))
    if not is_present(profile):
        return frozenset(), []
    if profile not in LIBRARY_MODULE_PROFILES:
        return frozenset(), [
            f"profile {profile!r} is not one of the library's module-type profiles, "
            "so it and its attribute data were not written"
        ]
    document["profile"] = profile
    attributes = field(source, "attributes")
    if attributes:
        document["attribute_data"] = dict(attributes)
    return frozenset({"profile", "attributes"}), []


def back_fill_legacy_front_ports(
    raw: list[Any], carried: list[dict[str, Any]]
) -> list[str]:
    """Give pre-4.5 front ports the ``positions`` the library schema requires.

    ``positions`` arrived on ``FrontPortTemplate`` in NetBox 4.5 alongside the
    many-to-many rear-port mapping. Before that a front port occupied exactly
    one rear-port position, so ``1`` is what the older model means rather than
    a value invented to satisfy the schema — the distinction the rest of this
    module keeps by reporting unset fields instead of filling them.

    The note is still emitted, because the export report is where a reader
    finds out which shape their NetBox spoke.

    Args:
        raw: The raw front-port template objects, before carrying.
        carried: The carried entries, modified in place.

    Returns:
        One note when the pre-4.5 shape was seen, otherwise nothing.
    """
    if not uses_legacy_port_shape(raw):
        return []
    for entry in carried:
        entry.setdefault("positions", 1)
    return [
        f"front-ports: NetBox older than {NETBOX_PORT_MAPPING_VERSION}, which has no "
        "front-port 'positions' and one rear port per front port; read the older "
        "shape and set positions to 1"
    ]


def missing_required(entries: list[dict[str, Any]], list_name: str) -> list[str]:
    """Report entries missing a field the library schema requires.

    NetBox is the looser of the two: a power port with no type is valid
    there and invalid in the library format. Emitting it anyway is right —
    the data is real — but saying nothing would hand over a file that fails
    the library's own validation for reasons that look like our bug.

    Args:
        entries: The carried component entries.
        list_name: The devicetype-library list they belong to.

    Returns:
        One note per missing field, naming how many entries lack it.
    """
    notes: list[str] = []
    for field in REQUIRED_COMPONENT_FIELDS.get(list_name, ()):
        count = sum(1 for entry in entries if field not in entry)
        if count:
            notes.append(
                f"{list_name}: {count} of {len(entries)} unset {field!r}, "
                "which the library schema requires"
            )
    return notes


def render_document(document: dict[str, Any]) -> str:
    """Render one document as devicetype-library YAML."""
    body = yaml.safe_dump(
        document,
        sort_keys=False,
        default_flow_style=False,
        allow_unicode=True,
        width=100,
    )
    return f"---\n{body}"


def output_path(
    document: dict[str, Any],
    out_dir: Path,
    is_module: bool,
    taken: set[Path] | None = None,
) -> Path:
    """Return the library's path for a document, avoiding collisions.

    The library lays files out as ``<Manufacturer>/<slug>.yaml``. Module
    types have no slug, so the model stands in, matching how the converter
    identifies them.

    Sanitising a name can collapse two distinct records onto one path.
    NetBox enforces ``(manufacturer, slug)`` and ``(manufacturer, model)``
    uniqueness, but not after the substitutions below: a module type named
    ``EX9200 32XS`` and one named ``EX9200-32XS`` are both legal and both
    want ``EX9200-32XS.yaml``. Passing ``taken`` makes the second one land
    beside the first instead of on top of it.

    Args:
        document: The assembled library document.
        out_dir: Root of the output tree.
        is_module: Whether this is a module type.
        taken: Paths already claimed, updated in place. When ``None`` no
            collision handling is applied.

    Returns:
        The path to write to.
    """
    manufacturer = str(document.get("manufacturer") or "Unknown")
    stem = str(document.get("slug") or document.get("model") or "unnamed")
    safe = _safe(stem.replace(" ", "-"), "unnamed")
    root = out_dir / ("module-types" if is_module else "device-types") / _safe(manufacturer)

    path = root / f"{safe}.yaml"
    if taken is None:
        return path
    suffix = 1
    while path in taken:
        suffix += 1
        path = root / f"{safe}-{suffix}.yaml"
    taken.add(path)
    return path


#: Path segments that would move the write somewhere other than where the
#: layout says. A NetBox manufacturer is free text, so these are reachable.
_RESERVED_SEGMENTS = frozenset({"", ".", ".."})


def _safe(name: str, fallback: str = "Unknown") -> str:
    """Reduce a name to a single, inert path segment.

    ``..`` has to be rejected rather than merely slash-stripped: a
    manufacturer named ``..`` lands the file in the output root instead of
    under ``device-types/``, where it can collide with the module-types
    tree and breaks the layout the converter walks.

    Args:
        name: The raw NetBox name.
        fallback: Used when the name reduces to nothing usable.

    Returns:
        A single path segment safe to join.
    """
    segment = name.replace("/", "-").replace("\\", "-").strip()
    return fallback if segment in _RESERVED_SEGMENTS else segment


# --------------------------------------------------------------------------
# Export
# --------------------------------------------------------------------------


def _only_in_use(objects: list[Any], *, is_module: bool) -> tuple[list[Any], int]:
    """Keep the types that are actually used, and count the undecidable ones.

    A record whose count is *absent* is kept rather than dropped. Treating a
    missing field as zero would silently export nothing against any NetBox
    that does not report the count, which is the same silent-empty-export
    failure a wrong ``--url`` used to cause.

    Args:
        objects: Device or module types from NetBox.
        is_module: Whether these are module types.

    Returns:
        ``(kept, undecidable)``.
    """
    counter = "module_count" if is_module else "device_count"
    kept: list[Any] = []
    undecidable = 0
    for obj in objects:
        count = field(obj, counter)
        if count is None:
            undecidable += 1
            kept.append(obj)
        elif count > 0:
            kept.append(obj)
    return kept, undecidable


def _identity(obj: Any) -> tuple[str, str, str]:
    """A stable sort key for one device or module type.

    Sorts on the name a record competes for, then on its full identity, so
    the ordering does not change when NetBox reorders its results.
    """
    manufacturer = str(unwrap(field(obj, "manufacturer")) or "")
    stem = str(field(obj, "slug") or field(obj, "model") or "")
    return (manufacturer, stem.replace("/", "-").replace(" ", "-"), stem)


def _expected_stem(document: dict[str, Any]) -> str:
    """The file stem a document would get if nothing else had claimed it."""
    stem = str(document.get("slug") or document.get("model") or "unnamed")
    return stem.replace("/", "-").replace(" ", "-")


def chunked(items: list[Any], size: int) -> list[list[Any]]:
    """Split a list into fixed-size chunks."""
    return [items[i : i + size] for i in range(0, len(items), size)]


def fetch_components(
    source: Source, ids: list[Any], *, is_module: bool
) -> dict[Any, dict[str, list[Any]]]:
    """Fetch every component template for a set of device or module types.

    NetBox accepts a repeated id filter, so components for many parents come
    back per endpoint rather than per parent — ten calls per batch instead of
    ten per device type.

    Args:
        source: Where to read from.
        ids: Device-type or module-type ids.
        is_module: Whether the ids are module types.

    Returns:
        Components keyed by parent id, then by library list name.
    """
    key = "module_type_id" if is_module else "device_type_id"
    parent = "module_type" if is_module else "device_type"
    grouped: dict[Any, dict[str, list[Any]]] = {i: {} for i in ids}

    for endpoint, list_name in DEVICE_COMPONENTS:
        if is_module and list_name not in MODULE_COMPONENT_LISTS:
            continue
        for batch in chunked(ids, ID_BATCH):
            for item in source.records(endpoint, **{key: batch}):
                owner = field(field(item, parent), "id")
                if owner in grouped:
                    grouped[owner].setdefault(list_name, []).append(item)
    return grouped


def _select(
    source: Source,
    endpoint: str,
    *,
    filters: dict[str, Any],
    in_use: bool,
    is_module: bool,
) -> tuple[list[Any], list[str]]:
    """Fetch the objects one endpoint contributes, and say what narrowed them.

    Args:
        source: Where to read from.
        endpoint: The dotted endpoint to read.
        filters: Query filters selecting which types to export.
        in_use: Restrict to types with at least one instance.
        is_module: Whether this endpoint serves module types.

    Returns:
        ``(objects, notes)``.
    """
    notes: list[str] = []
    # A module type has no slug, and NetBox's strict filtering rejects an
    # unknown filter with a 400 rather than ignoring it — so passing the
    # device-type slug filter here would abort the whole export.
    applicable = {k: v for k, v in filters.items() if not (is_module and k == "slug")}
    if is_module and "slug" in filters:
        notes.append(
            "--slug selects device types by slug, and a module type has none, "
            "so it does not narrow them: every module type matching the "
            "remaining filters is exported. Use --manufacturer to narrow "
            "module types."
        )
    objects = list(source.records(endpoint, **applicable))
    if in_use:
        objects, unknown = _only_in_use(objects, is_module=is_module)
        if unknown:
            notes.append(
                f"{endpoint}: {unknown} record(s) kept because this NetBox did not "
                "report a usage count — --in-use could not judge them"
            )
    return objects, notes


def _write_one(
    obj: Any,
    components: dict[str, list[dict[str, Any]]],
    out_dir: Path,
    taken: set[Path],
    *,
    is_module: bool,
) -> tuple[Path, list[str]]:
    """Build and write one library file, and report what it cost.

    Args:
        obj: The device-type or module-type object.
        components: Its component templates, keyed by library list name.
        out_dir: Directory to write the library tree into.
        taken: Paths already used this run, for collision disambiguation.
        is_module: Whether this is a module type.

    Returns:
        ``(path, notes)``, each note already prefixed with the model.
    """
    document, doc_notes = build_document(obj, components, is_module=is_module)
    path = output_path(document, out_dir, is_module, taken)
    if path.stem != _expected_stem(document):
        doc_notes.append(
            f"file name collided after sanitising; written as {path.name} "
            "so it does not overwrite the record it collided with"
        )
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render_document(document), encoding="utf-8")
    model = document.get("model", "?")
    return path, [f"{model}: {note}" for note in doc_notes]


def export(
    source: Source,
    out_dir: Path,
    *,
    filters: dict[str, Any],
    in_use: bool,
    include_modules: bool,
) -> tuple[list[Path], list[str]]:
    """Run the export.

    Args:
        source: Where to read from.
        out_dir: Directory to write the library tree into.
        filters: Query filters selecting which types to export.
        in_use: Restrict device types to those with at least one device.
        include_modules: Also export module types.

    Returns:
        ``(written_paths, notes)``.
    """
    written: list[Path] = []
    notes: list[str] = []
    taken: set[Path] = set()

    for is_module, endpoint in ((False, DEVICE_TYPES), (True, MODULE_TYPES)):
        if is_module and not include_modules:
            continue
        objects, selection_notes = _select(
            source, endpoint, filters=filters, in_use=in_use, is_module=is_module
        )
        notes.extend(selection_notes)
        if not objects:
            continue

        ids = [field(o, "id") for o in objects if field(o, "id") is not None]
        components = fetch_components(source, ids, is_module=is_module)

        # Sort before writing so collision suffixes are deterministic. Two
        # records whose names collide only after sanitising are assigned
        # `-2` by arrival order otherwise, which swaps their contents between
        # runs whenever NetBox returns them in a different order — a spurious
        # diff, and unstable identities for anything built on the filenames.
        objects.sort(key=_identity)

        for obj in objects:
            owned = components.get(field(obj, "id")) or {}
            path, doc_notes = _write_one(
                obj, owned, out_dir, taken, is_module=is_module
            )
            written.append(path)
            notes.extend(doc_notes)

    for endpoint in sorted(getattr(source, "missing_endpoints", ())):
        notes.append(f"{endpoint} — endpoint absent from this NetBox, list not exported")
    return written, notes


#: Subdirectories of the output directory that this exporter owns. A run
#: replaces the ones it produced and leaves anything else in the directory
#: alone, so pointing ``--output-dir`` at a working directory is safe.
LIBRARY_SUBTREES: tuple[str, ...] = ("device-types", "module-types")


def _swap_in(stage: Path, out_dir: Path) -> list[str]:
    """Replace each exported subtree with the staged one, and say what went.

    Args:
        stage: The staging directory holding this run's output.
        out_dir: The directory the caller asked for.

    Returns:
        A note per subtree that had files this run did not reproduce.
    """
    notes: list[str] = []
    for subtree in LIBRARY_SUBTREES:
        staged = stage / subtree
        if not staged.is_dir():
            continue
        live = out_dir / subtree
        if live.is_dir():
            fresh = {p.relative_to(staged) for p in staged.rglob("*") if p.is_file()}
            stale = {p.relative_to(live) for p in live.rglob("*") if p.is_file()} - fresh
            if stale:
                notes.append(
                    f"{subtree}: removed {len(stale)} file(s) left by an earlier "
                    "export that this run did not produce; the converter would "
                    "otherwise have read them as part of it"
                )
            shutil.rmtree(live)
        staged.replace(live)
    return notes


def _remove_unproduced(stage: Path, out_dir: Path) -> list[str]:
    """Remove each owned subtree this run did not produce at all.

    ``_swap_in`` only visits subtrees the run staged, so a run without
    ``--module-types`` used to leave an earlier run's ``module-types/`` in
    place: this run's device types beside another run's module types, read
    by the converter as one export.

    Args:
        stage: The staging directory holding this run's output.
        out_dir: The directory the caller asked for.

    Returns:
        A note per subtree removed.
    """
    notes: list[str] = []
    for subtree in LIBRARY_SUBTREES:
        live = out_dir / subtree
        if (stage / subtree).is_dir() or not live.is_dir():
            continue
        stale = sum(1 for p in live.rglob("*") if p.is_file())
        shutil.rmtree(live)
        notes.append(
            f"{subtree}: removed {stale} file(s) left by an earlier export; this "
            "run produced none, and the converter would otherwise have read them "
            "as part of it"
        )
    return notes


def export_tree(
    source: Source,
    out_dir: Path,
    *,
    filters: dict[str, Any],
    in_use: bool,
    include_modules: bool,
) -> tuple[list[Path], list[str]]:
    """Export into a staging directory, then swap it in.

    Writing in place leaves two kinds of wreckage. A narrower second run
    (``--manufacturer juniper`` into a directory that already holds a full
    export) leaves the earlier files beside the new ones, and the converter
    reads the mixture without noticing. A run that fails half way leaves the
    same mix. Staging makes the output directory change only on success, and
    only into the state this run actually produced.

    Args:
        source: Where to read from.
        out_dir: Directory to write the library tree into.
        filters: Query filters selecting which types to export.
        in_use: Restrict device types to those with at least one device.
        include_modules: Also export module types.

    Returns:
        ``(written_paths, notes)``, the paths in their final location.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    stage = Path(tempfile.mkdtemp(prefix=".netbox-export-", dir=out_dir))
    try:
        staged_paths, notes = export(
            source,
            stage,
            filters=filters,
            in_use=in_use,
            include_modules=include_modules,
        )
        # A run that matched nothing exits 2 and changes nothing: removing the
        # previous export because of a mistyped filter would be destructive.
        if staged_paths:
            notes.extend(_remove_unproduced(stage, out_dir))
        notes.extend(_swap_in(stage, out_dir))
    finally:
        shutil.rmtree(stage, ignore_errors=True)
    return [out_dir / p.relative_to(stage) for p in staged_paths], notes


# --------------------------------------------------------------------------
# CLI
# --------------------------------------------------------------------------


def prompt_for_token() -> str:
    """Ask for the API token at the keyboard without echoing it.

    The token is read here rather than from an environment variable, so it
    never sits in the shell's environment, its history, or the conversation
    of an agent that runs the script.

    Returns:
        The token, or an empty string when stdin is not a terminal, since
        there is then no one to ask, or when the user ends the input with
        Ctrl-D.

    Raises:
        ExportError: When the terminal cannot hide what is typed. ``getpass``
            only warns about that and then reads with echo on, which would
            show the token on screen, so the warning stops the run before
            anything is read.
    """
    if not sys.stdin.isatty():
        return ""
    with warnings.catch_warnings():
        warnings.simplefilter("error", getpass.GetPassWarning)
        try:
            return getpass.getpass("NetBox API token: ").strip()
        except getpass.GetPassWarning as exc:
            raise ExportError(
                "This terminal cannot hide the token as you type it, so the "
                "script did not ask for it. Run it in another terminal."
            ) from exc
        except EOFError:
            return ""


#: The report's file name inside ``--output-dir``. It sits beside the
#: library subtrees, not inside one, so a later export does not sweep it
#: away as a stale definition and the converter never reads it as one.
REPORT_NAME = "export-report.md"


def write_report(out_dir: Path, notes: list[str]) -> Path:
    """Write the notes to a report file in the output directory.

    The user runs the export in their own terminal, so what it prints there
    never reaches an agent. The file does, and it is rewritten on every run
    so an earlier run's notes are never read as this one's.

    Args:
        out_dir: The directory the caller asked for.
        notes: What did not come across cleanly.

    Returns:
        The path of the report.
    """
    out_dir.mkdir(parents=True, exist_ok=True)
    lines = ["# NetBox export report", ""]
    if notes:
        lines += ["Not carried into the library format:", ""]
        lines += [f"- {note}" for note in notes]
    else:
        lines.append("Nothing was reported as not carried into the library format.")
    path = out_dir / REPORT_NAME
    path.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


def read_token(args: argparse.Namespace) -> str:
    """Get the API token the way the command line asks for.

    ``--token-stdin`` reads it from a pipe, for a run with no terminal.
    ``--token`` still works but is deprecated, because the token then sits in
    the shell history. With neither, the user is asked at the keyboard.

    Raises:
        ExportError: When both options are given, or when ``--token-stdin``
            is given but stdin is a terminal, where the token would be typed
            with echo on.
    """
    if args.token_stdin and args.token:
        raise ExportError("Give the token with --token-stdin or --token, not both.")
    if args.token_stdin:
        if sys.stdin.isatty():
            raise ExportError(
                "--token-stdin reads a token piped into the script, but stdin "
                "is a terminal. Leave the option out to be asked for the token."
            )
        return sys.stdin.readline().strip()
    if args.token:
        print(
            "warning: --token is deprecated and will be removed, because the "
            "token ends up in the shell history. Use --token-stdin, or leave "
            "both out to be asked for the token.",
            file=sys.stderr,
        )
        return args.token
    return prompt_for_token()


def build_parser() -> argparse.ArgumentParser:
    """Build the command-line argument parser."""
    parser = argparse.ArgumentParser(
        prog="netbox_export_device_types.py",
        description="Export device and module types from a live NetBox into "
        "devicetype-library YAML, ready for netbox_to_infrahub_templates.py.",
    )
    parser.add_argument("--url", required=True, help="Base URL of the NetBox instance.")
    parser.add_argument(
        "--token-stdin",
        action="store_true",
        help="Read the API token from the first line of stdin, for a run with no "
        "terminal, such as `--token-stdin < ~/.netbox-token`. Without it, the "
        "script asks for the token at the keyboard when stdin is a terminal, "
        "and stops when it is not.",
    )
    # Deprecated: a token on the command line lands in the shell history and
    # in the conversation of an agent that writes the command.
    parser.add_argument("--token", default="", help=argparse.SUPPRESS)
    parser.add_argument(
        "--output-dir", required=True, type=Path, help="Directory to write into."
    )
    parser.add_argument(
        "--manufacturer",
        action="append",
        default=[],
        metavar="SLUG",
        help="Restrict to a manufacturer slug. Repeatable.",
    )
    parser.add_argument(
        "--slug",
        action="append",
        default=[],
        help="Restrict to a device-type slug. Repeatable.",
    )
    parser.add_argument(
        "--in-use",
        action="store_true",
        help="Only types that are in use — device types with at least one device, and "
        "module types with at least one module. Usually what you want.",
    )
    parser.add_argument(
        "--module-types", action="store_true", help="Also export module types."
    )
    parser.add_argument(
        "--timeout", type=float, default=30.0, help="Per-request timeout."
    )
    parser.add_argument(
        "--insecure",
        action="store_true",
        help="Skip TLS verification (self-signed certs).",
    )
    return parser


#: The selection flags, each named after the NetBox filter it sends.
FILTER_FLAGS: tuple[str, ...] = ("manufacturer", "slug")


def selection_filters(args: argparse.Namespace) -> dict[str, Any]:
    """Turn CLI selection arguments into pynetbox filters.

    A list value becomes a repeated query parameter, which is how NetBox
    expresses "any of these".
    """
    filters: dict[str, Any] = {}
    if args.manufacturer:
        filters["manufacturer"] = args.manufacturer
    if args.slug:
        filters["slug"] = args.slug
    return filters


def main(argv: list[str] | None = None) -> int:
    """Run the exporter.

    Args:
        argv: Command-line arguments; defaults to ``sys.argv[1:]``.

    Returns:
        The process exit code.
    """
    args = build_parser().parse_args(argv)
    try:
        token = read_token(args)
        if not token:
            raise ExportError(
                "No API token. Run the script in a terminal to be asked for it, "
                "or pipe it in with --token-stdin."
            )
        if urllib.parse.urlparse(args.url).scheme not in ("http", "https"):
            raise ExportError(f"--url must be an http(s) URL, got {args.url!r}")

        source = NetBoxSource(
            args.url, token, verify=not args.insecure, timeout=args.timeout
        )
        written, notes = export_tree(
            source,
            args.output_dir,
            filters=selection_filters(args),
            in_use=args.in_use,
            include_modules=args.module_types,
        )
    except NoMatch as exc:
        print(f"NetBox matched nothing: {exc}", file=sys.stderr)
        return 2
    except ExportError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    # Report the notes before deciding the exit code: an empty export is
    # exactly when the reader most needs to know what was skipped and why.
    if notes:
        print("\nNot carried into the library format:", file=sys.stderr)
        for note in notes:
            print(f"  - {note}", file=sys.stderr)

    if not written:
        print("\nNo device types matched the given filters.", file=sys.stderr)
        return 2

    # Only after something was written: a run that matches nothing changes
    # nothing in the output directory, and that includes the report.
    report = write_report(args.output_dir, notes)
    print(f"\nReport written to {report}", file=sys.stderr)

    for path in written:
        print(path)
    print(f"\n{len(written)} file(s) written to {args.output_dir}", file=sys.stderr)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
