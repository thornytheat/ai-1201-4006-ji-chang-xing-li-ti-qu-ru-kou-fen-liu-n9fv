from copy import deepcopy
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from beltpilot.domain import ArrivalVisitor, TerminalRelease, SignRevision, canonical
from beltpilot.engine import ReclaimDesk, fixture_at, sample_actor
from beltpilot.arrival_identity.service import prepare
from beltpilot.terminal_campaigns.service import resolve
from beltpilot.belt_signage.service import retrieve
from beltpilot.opening_checks.service import filter_records
from beltpilot.traffic_breaker.service import rank


class CaseData(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixture = Path(__file__).resolve().parents[1] / 'sample_data' / 'terminal_signs.json'
        cls.demo = fixture_at(fixture)

    def setUp(self):
        scratch = TemporaryDirectory()
        self.addCleanup(scratch.cleanup)
        self.path = Path(scratch.name) / 'ops.sqlite'
        self.desk = ReclaimDesk(self.path, lambda:self.demo['clock'])
        self.desk.seed(self.demo)
        self.actor = sample_actor(self.demo)
        self.request = deepcopy(self.demo['request'])
        self.frame, _ = self.desk.store.frame(self.demo['clock'])
        self.query = prepare(self.request,self.actor,self.frame,self.demo['clock'])
        self.source = resolve(self.frame,self.query)
        self.admitted, self.denials = filter_records(self.query,self.source,self.frame)
        self.offers = retrieve(self.query,self.source,self.admitted,self.frame)
        self.choice = rank(self.query,self.offers,self.source,self.frame)

    def with_state(self, **settings):
        original = self.frame
        state = deepcopy(original.data)
        state.update(settings)
        return TerminalRelease(SignRevision(original.campaign_revision.cursor,original.campaign_revision.generation,original.campaign_revision.digest),state)

    def public_json(self, value):
        return canonical(value)
