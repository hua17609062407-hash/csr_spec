"""etcd v3.5 gateway adapter for an isolated release-ledger experiment."""
from base64 import b64decode, b64encode
from copy import deepcopy
import json
from time import perf_counter_ns
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import ProxyHandler, Request, build_opener

from ..contracts.schemas import canonical


class EtcdError(RuntimeError):
    pass


def encoded(value):
    return b64encode(value).decode("ascii")


def decode_key(entry):
    return b64decode(entry["key"]).decode()


def decode_cell(entry):
    return {"rev": int(entry["mod_revision"]), "value": json.loads(b64decode(entry["value"]))}


class RealEtcd:
    """Use only with a fresh namespace on a dedicated local etcd v3.5 service."""

    def __init__(self, endpoint, namespace, timeout=3):
        parsed = urlsplit(endpoint)
        if (parsed.scheme != "http" or parsed.hostname not in ("127.0.0.1", "::1")
                or parsed.path not in ("", "/") or parsed.username is not None or parsed.query or parsed.fragment):
            raise ValueError("The experimental etcd gateway must use a local loopback endpoint")
        if not namespace.startswith("/csr-spec-stage3/") or not namespace.endswith("/"):
            raise ValueError("Invalid Stage 3 namespace")
        self.endpoint = endpoint.rstrip("/")
        self.namespace = namespace
        self.timeout = timeout
        self._http = build_opener(ProxyHandler({}))
        self._sequence = 0
        self.events = []
        self.server_version = self._request("/version")["etcdserver"]
        if not self.server_version.startswith("3.5."):
            raise EtcdError(f"Stage 3 requires etcd v3.5, found {self.server_version}")
        self.initial_revision, initial = self.snapshot()
        if initial:
            raise EtcdError("Stage 3 requires an empty namespace at the start of every control")

    def _request(self, path, body=None):
        payload = None if body is None else canonical(body)
        request = Request(self.endpoint + path, data=payload, headers={"Content-Type": "application/json"})
        try:
            with self._http.open(request, timeout=self.timeout) as response:
                return json.load(response)
        except HTTPError as error:
            raise EtcdError(f"{path}: HTTP {error.code} {error.reason}") from error
        except (URLError, OSError, ValueError) as error:
            raise EtcdError(f"{path}: {error}") from error

    def _key(self, key):
        if not key.startswith("/"):
            raise ValueError("Logical etcd keys must be absolute")
        return encoded((self.namespace[:-1] + key).encode())

    @property
    def revision(self):
        response = self._request("/v3/kv/range", {"key": self._key("/__revision_anchor")})
        return int(response["header"]["revision"])

    def tick(self):
        self._sequence += 1
        return self._sequence

    def record(self, kind, **fields):
        revision = fields.pop("revision", None)
        if revision is None:
            revision = self.revision
        self.events.append(deepcopy(dict(seq=self.tick(), kind=kind, revision=revision, **fields)))

    def read(self, keys, revision=None, *, purpose, request):
        keys = sorted(set(keys))
        if not keys:
            raise ValueError("Read at least one key")
        ranges = []
        for key in keys:
            operation = {"key": self._key(key)}
            if revision is not None:
                operation["revision"] = str(revision)
            ranges.append({"request_range": operation})
        body = self._request("/v3/kv/txn", {"success": ranges})
        server_revision = int(body["header"]["revision"])
        read_revision = server_revision if revision is None else revision
        snapshot = {}
        for key, result in zip(keys, body["responses"], strict=True):
            entries = result["response_range"].get("kvs", [])
            if len(entries) > 1 or (entries and entries[0]["key"] != self._key(key)):
                raise EtcdError("A single-key range returned an unexpected key")
            snapshot[key] = decode_cell(entries[0]) if entries else {"rev": 0, "value": None}
        self.record("read", revision=server_revision, purpose=purpose, request=request, keys=keys,
                    read_revision=read_revision)
        return snapshot

    def txn(self, compares, writes, *, purpose, request=None, lose_response=False):
        if not writes:
            raise ValueError("Use read for a read-only transaction")
        if any(type(revision) is not int or revision < 0 for revision in compares.values()):
            raise ValueError("ModRevision must be a nonnegative integer")
        checks = [
            {"key": self._key(key), "target": "MOD", "result": "EQUAL", "mod_revision": str(revision)}
            for key, revision in sorted(compares.items())
        ]
        puts = [{"request_put": {"key": self._key(key), "value": encoded(canonical(value))}}
                for key, value in sorted(writes.items())]
        start = perf_counter_ns()
        response = self._request("/v3/kv/txn", {"compare": checks, "success": puts, "failure": []})
        elapsed_ns = perf_counter_ns() - start
        succeeded = response.get("succeeded", False)
        revision = int(response["header"]["revision"])
        self.record("txn", revision=revision, compares=compares, purpose=purpose, request=request,
                    submitted_keys=sorted(writes), succeeded=succeeded, response_lost=bool(succeeded and lose_response),
                    wire_compares=checks, receipt=response, rpc_latency_ns=elapsed_ns)
        return None if succeeded and lose_response else succeeded

    def snapshot(self, revision=None):
        prefix = self.namespace.encode()
        # The final ASCII slash can be incremented to the exclusive lexical end.
        end = prefix[:-1] + b"0"
        operation = {"key": encoded(prefix), "range_end": encoded(end)}
        if revision is not None:
            operation["revision"] = str(revision)
        result = self._request("/v3/kv/range", operation)
        if result.get("more"):
            raise EtcdError("Incomplete audit prefix snapshot")
        server_revision = int(result["header"]["revision"])
        cells = {decode_key(entry)[len(self.namespace) - 1:]: decode_cell(entry)
                 for entry in result.get("kvs", [])}
        return server_revision, cells

    def revision_log(self):
        """Observe changes from server revision snapshots for the unchanged disjoint judge."""
        log = deepcopy(self.events)
        previous = self.initial_revision
        saw_initialization = False
        for event in log:
            if event["kind"] != "txn":
                continue
            revision = event["revision"]
            before_revision = revision - int(event["succeeded"])
            if before_revision != previous:
                raise EtcdError("Unobserved revision in the dedicated test cluster")
            event["before_etcd_revision"] = before_revision
            event["before_revision"] = before_revision
            event["writes"] = {}
            if event["succeeded"]:
                _, before = self.snapshot(before_revision)
                _, after = self.snapshot(revision)
                delta = {key: entry["value"] for key, entry in after.items() if entry["rev"] == revision}
                if set(delta) != set(event["submitted_keys"]) or not before.keys() <= after.keys():
                    raise EtcdError("Observed etcd changes differ from the successful transaction")
                if not saw_initialization:
                    if before or event["purpose"] != "initialize":
                        raise EtcdError("Audit history must start from an empty namespace")
                    # The original judge treats a namespace before its first write as revision 0.
                    # Preserve the cluster's actual pre-state revision in before_etcd_revision.
                    event["before_revision"] = 0
                    saw_initialization = True
                event["writes"] = delta
            previous = revision
        if self.revision != previous:
            raise EtcdError("Unobserved revision at end of the dedicated test run")
        return log
