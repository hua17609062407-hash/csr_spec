"""Deterministic read-only probe scheduling over the frozen Stage 2 alphabet."""
import json

from ..contracts.schemas import Symbol, Transcript
from ..contracts.transcript_auditor import TranscriptAuditor, planner_input
from ..experiments.stage2_probe_tree import FROZEN, planner_menus, read_response


def probe_menus(context, transcript):
    """Replay the fixed probe order within the revision segment encoded by T."""
    menus = planner_menus(context, transcript)
    used = 0
    for symbol in transcript.symbols:
        if symbol.kind == "OBS":
            used += 1
        elif symbol.kind == "RETRY":
            used = 0
    if used > len(context["probes"]):
        raise ValueError("Transcript contains too many probes in one revision")
    return dict(menus, probes=menus["probes"][used:])


def select_probe(payload):
    request = json.loads(payload)
    context = request["K_0"]
    symbols = tuple(Symbol(item["kind"], item["code"], item["slot"], tuple(item["diff"])) for item in request["T"])
    menus = probe_menus(context, Transcript(context["budget"], symbols))
    return menus["probes"][0] if menus["probes"] else None


class ProbeSession:
    """The only visible revision boundary is a charged RETRY symbol."""

    def __init__(self, backend, context, interface, request_id):
        if (context["budget"] != interface["budget"]
                or context["interface_sha256"] != FROZEN["interface.json"]
                or context["probes"] != sorted(interface["probes"])
                or context["repairs"] != interface["repairs"]):
            raise ValueError("Invalid frozen probe context")
        self.backend = backend
        self.context = json.loads(json.dumps(context))
        self.definitions = interface["probes"]
        self.request_id = request_id
        self.revision = backend.revision
        self.transcript = Transcript(context["budget"])
        self.auditor = TranscriptAuditor(self.context, context["budget"], self.backend.record)

    def probe(self):
        payload = planner_input(self.context, self.transcript)
        name = self.auditor.invoke(select_probe, payload, self.transcript)
        if name is None:
            return None
        definition = self.definitions[name]

        def read(key):
            snapshot = self.backend.read([key], self.revision, purpose="stage3_mainline_probe",
                                         request=self.request_id)
            return snapshot[key]["value"]

        symbol = read_response(definition, read)
        self.transcript = self.transcript.append(symbol)
        return symbol

    def sync(self):
        if len(self.transcript.symbols) >= self.transcript.budget or any(
            symbol.kind == "STOP" for symbol in self.transcript.symbols
        ):
            return False
        revision = self.backend.revision
        if revision < self.revision:
            raise ValueError("Committed revision regressed")
        if revision == self.revision:
            return False
        self.transcript = self.transcript.append(Symbol("RETRY"))
        self.revision = revision
        return True
