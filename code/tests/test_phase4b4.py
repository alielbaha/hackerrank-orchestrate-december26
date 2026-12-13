"""Blind boundary, temporal robustness, and funding authority regressions."""

from dataclasses import replace
from contextlib import closing
from datetime import date
from hashlib import sha256
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest

from audit_4b4 import perturb
from blind_4b4 import BlindLedger
from observation_cache import key, view_identity
from policy_4b4 import contradictory
from proof_media_4b4 import Proof, ScopedReviewGate
from refine_4b4 import adaptive_windows
from requirements import Resolution
from select_4b4 import freeze


class BlindEvidenceTests(unittest.TestCase):
    def test_window_recovery_tolerates_origin_shift_and_endpoint_jitter(self):
        raw = {"facts": [{"kind": "visible_text", "status": "observed", "value": "Open dropdown",
                          "interval_ms": [4500, 7250]}]}
        for shift in (0, 1837, 7000):
            for jitter in (-150, 0, 32, 150, 250):
                windows = adaptive_windows(perturb(raw, shift, jitter), [(shift, 10005 + shift)])
                self.assertTrue(any(lo <= 7100 + shift < hi for lo, hi in windows))
                self.assertTrue(all(shift <= lo < hi <= 10005 + shift for lo, hi in windows))

    def test_contradiction_requires_matching_scope(self):
        present = {"kind": "visible_text", "status": "observed", "value": "label", "interval_ms": [100, 200]}
        absent = {**present, "status": "absent_in_reviewed_view", "interval_ms": [130, 150]}
        self.assertTrue(contradictory([present, absent]))
        self.assertFalse(contradictory([present, {**absent, "interval_ms": [200, 300]}]))

    def test_freeze_is_write_once_and_rejected_records_stay_outside_cache(self):
        with TemporaryDirectory() as folder:
            location = Path(folder)
            self.assertEqual(freeze(location / "initial.json", {"view": 1}),
                             sha256((location / "initial.json").read_bytes()).hexdigest())
            with self.assertRaises(FileExistsError):
                freeze(location / "initial.json", {"view": 2})
            ledger = BlindLedger(location / "blind.sqlite")
            uid = ledger.reserve("untrusted", 0, {"reserved_usd": 0, "input_token_estimate_bound": 4})
            ledger.finish(uid, "invalid_response", {"finish_reason": "STOP"}, None, {"unverified": True})
            self.assertIsNone(ledger.lookup("untrusted"))
            self.assertNotIn("reserved_usd", ledger.report()[0])
            self.assertNotIn("input_token_estimate_bound", ledger.report()[0])

    def test_tampered_cache_is_rejected(self):
        with TemporaryDirectory() as folder:
            ledger = BlindLedger(Path(folder) / "records.sqlite")
            uid = ledger.reserve("same", 0, {})
            ledger.finish(uid, "completed", {}, 0, {"label": "untrusted"})
            with closing(ledger.connect()) as db, db:
                db.execute("UPDATE cache SET record='{}'")
            with self.assertRaisesRegex(ValueError, "integrity"):
                ledger.lookup("same")

    def test_read_boundary_rejects_dot_dot_escape(self):
        script = """
from pathlib import Path
import sys
from blind_4b4 import install_read_boundary
root = Path(sys.argv[1]); allowed=root/'allowed'
install_read_boundary([allowed,Path(sys.base_prefix)],[])
assert (allowed/'visible').read_text() == 'allowed'
for path in (root/'reference', allowed/'..'/'reference'):
    try:
        path.read_bytes()
    except PermissionError:
        continue
    raise AssertionError('reference read succeeded')
"""
        with TemporaryDirectory() as folder:
            root = Path(folder)
            (root / "allowed").mkdir()
            (root / "allowed/visible").write_text("allowed")
            (root / "reference").write_text("hidden")
            result = subprocess.run([sys.executable, "-B", "-c", script, folder],
                                    cwd=Path(__file__).resolve().parents[1], capture_output=True, timeout=15)
            self.assertEqual(result.returncode, 0, result.stderr.decode(errors="replace"))


class AuthorityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = Path(folder.name)
        (self.root / "media").mkdir()
        self.video = self.root / "media/source.mp4"
        self.video.write_bytes(b"original")
        view = view_identity(sha256(b"original").hexdigest(), "video", intervals=[(100,300)], extraction={"test": "source"})
        self.proof = Proof("case", "scope", "ad", "2026-12-13", "limit", "rule", "media/source.mp4", key(view), view,
                           Resolution.VERIFIED, "Independent review", ("segment",))
        self.item = SimpleNamespace(key=("scope", "ad"), ad={"media_path": "media/source.mp4"},
                                    req=SimpleNamespace(cutoff=date(2026,12,13)), delivery_ids=["delivery"],
                                    limit={"limit_id": "limit", "reason": "rule"})
        self.source = SimpleNamespace(case_id="case", dataset=self.root)

    def apply(self, proofs, interval=(100,300)):
        return ScopedReviewGate(proofs)(self.source, self.item, "rule", [{"observed_intervals_ms": [list(interval)]}],
                                        ("segment",), None)

    def test_bound_source_and_current_rule_must_match(self):
        self.assertEqual(self.apply([self.proof]).status, Resolution.VERIFIED)
        self.assertIsNone(self.apply([self.proof], (301,500)))
        self.item.limit["reason"] = "changed"
        self.assertIsNone(self.apply([self.proof]))
        self.item.limit["reason"] = "rule"
        self.video.write_bytes(b"different")
        self.assertIsNone(self.apply([self.proof]))

    def test_no_proof_is_not_absence_and_disagreement_holds(self):
        self.assertIsNone(self.apply([]))
        conflict = replace(self.proof, status=Resolution.FAILED)
        self.assertEqual(self.apply([self.proof, conflict]).status, Resolution.UNRESOLVED)
        with self.assertRaises(ValueError):
            ScopedReviewGate([{"method": "hosted_model", "status": "verified"}])
