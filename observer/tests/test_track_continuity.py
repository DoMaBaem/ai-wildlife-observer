from pathlib import Path
from random import Random
from tempfile import TemporaryDirectory
import unittest

from PIL import Image

from observer.domain import Detection, utc_now
from observer.store import Store
from observer.vision import TrackContinuity


BOX = (0.2, 0.2, 0.8, 0.8)
CAT = "Domestic Cat"


def detection(track_id, species=CAT, box=BOX):
    return Detection(track_id, species, 0.7, box)


def image(seed):
    rng = Random(seed)
    rows = Image.frombytes("L", (30, 30), bytes(rng.randrange(256) for _ in range(900)))
    return rows.resize((100, 100), Image.Resampling.NEAREST).convert("RGB")


class TrackContinuityTest(unittest.TestCase):
    def setUp(self):
        self.link = TrackContinuity()
        self.photo = image(15)

    def test_brief_detection_loss_updates_one_observation_and_sends_one_alert(self):
        with TemporaryDirectory() as folder:
            store = Store(Path(folder))
            store.set_alert(CAT, True)
            first = self.link.resolve([detection(3)], self.photo, 0)
            self.assertEqual(self.link.resolve([], self.photo, 1.4), [])
            resumed = self.link.resolve([detection(8)], self.photo, 2.8)
            self.assertEqual(first[0].track_id, resumed[0].track_id)
            at = utc_now()
            self.assertEqual(len(store.record_frame("trial", at, first, b"", None)), 1)
            self.assertEqual(store.record_frame("trial", at, resumed, b"", None), [])
            with store.connect() as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM observation_events").fetchone()[0], 1)

    def test_same_class_can_still_produce_distinct_observations(self):
        first = self.link.resolve([detection(3)], self.photo, 0)[0].track_id
        different = self.link.resolve([detection(8)], image(112), 1)[0].track_id
        self.assertNotEqual(first, different)
        visible = self.link.resolve([detection(3), detection(8)], self.photo, 1.5)
        self.assertEqual({item.track_id for item in visible}, {first, different})

    def test_two_candidates_never_join_the_same_missing_track(self):
        first = self.link.resolve([detection(3)], self.photo, 0)[0].track_id
        candidates = self.link.resolve([detection(8), detection(9)], self.photo, 1)
        ids = {item.track_id for item in candidates}
        self.assertEqual(len(ids), 2)
        self.assertNotIn(first, ids)

    def test_another_species_or_long_gap_creates_a_new_id(self):
        first = self.link.resolve([detection(3)], self.photo, 0)[0].track_id
        other = self.link.resolve([detection(8, "Bobcat")], self.photo, 1)[0].track_id
        later = self.link.resolve([detection(9)], self.photo, 4.5)[0].track_id
        self.assertEqual(len({first, other, later}), 3)

    def test_original_tracker_id_resuming_later_remains_stable(self):
        first = self.link.resolve([detection(3)], self.photo, 0)[0].track_id
        later = self.link.resolve([detection(3)], self.photo, 5)[0].track_id
        self.assertEqual(first, later)


if __name__ == "__main__":
    unittest.main()
