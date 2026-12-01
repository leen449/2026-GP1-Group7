"""
backend_api/tests/test_cost_display_switch.py — unit tests for how displayCostSar/
displayCostSource get resolved now that the FINAL cost rule (report Section 4.3.3,
services/cost_final_rule.py) is the only live source — no env var, no runtime switch.
Covers:

  - _resolve_display_final: the final-rule-available path, and the v1 fallback when
    the final-rule computation itself failed/produced nothing for this case.
  - _recompute_display_cost_for_case: the shared helper admin-edit paths use to
    recompute the final rule + display from fresh Firestore state, including the
    failure-fallback and old-case (no costItems) behaviour.
  - _recalculate_admin_totals: confirms the display fields it writes come from the
    final rule, while estimatedCostSar/calibratedEstimatedCostSar keep being written
    exactly as before (storage is unconditional; only DISPLAY changed).

No Firestore, no network, no model calls -- Firestore is faked with the minimal
shape these functions actually read/write (collection/stream/to_dict/update), same
spirit as test_cost_v2_shadow.py's pure-function style.
"""
import os
import sys

TESTS_DIR = os.path.dirname(os.path.abspath(__file__))
BACKEND_DIR = os.path.dirname(TESTS_DIR)
if BACKEND_DIR not in sys.path:
    sys.path.insert(0, BACKEND_DIR)

import services.cost_estimation_services as ces  # noqa: E402


def _item(**kwargs):
    base = {"damageType": None, "part": None, "source": "seg_ioa", "severity": None}
    base.update(kwargs)
    return base


# ---- Fakes: just enough Firestore shape for the functions under test -------

class _FakeItemDoc:
    def __init__(self, data):
        self._data = data

    def to_dict(self):
        return self._data


class _FakeCostItemsCollection:
    def __init__(self, items):
        self._items = items

    def stream(self):
        return iter(_FakeItemDoc(i) for i in self._items)


class _FakeImageRef:
    """Doubles as both the image DocumentReference and (via to_dict) the data
    a later .to_dict() read sees -- so an update() made by one function is
    visible to the next function that reads this same ref."""

    def __init__(self, image_id, items, data=None):
        self.id = image_id
        self._items = items
        self._data = dict(data or {})
        self.updates = []

    def collection(self, name):
        assert name == "costItems"
        return _FakeCostItemsCollection(self._items)

    def update(self, fields):
        self.updates.append(fields)
        self._data.update(fields)

    def to_dict(self):
        return self._data


class _FakeImageDoc:
    def __init__(self, image_ref):
        self.id = image_ref.id
        self.reference = image_ref

    def to_dict(self):
        return self.reference.to_dict()


class _FakeImagesCollection:
    def __init__(self, image_refs):
        self._image_refs = image_refs

    def stream(self):
        return iter(_FakeImageDoc(ref) for ref in self._image_refs)


class _FakeCaseRef:
    def __init__(self, case_id, image_refs):
        self.id = case_id
        self._image_refs = image_refs
        self.updates = []

    def collection(self, name):
        assert name == "images"
        return _FakeImagesCollection(self._image_refs)

    def update(self, fields):
        self.updates.append(fields)


# ---- _resolve_display_final ---------------------------------------------------

def test_resolve_display_final_available():
    fields = ces._resolve_display_final({"costFinalSar": 123.45}, v1_total=100.0)
    assert fields == {"displayCostSar": 123.45, "displayCostSource": "final"}


def test_resolve_display_final_unavailable_falls_back_to_v1():
    """Old case (no costFinal fields yet) or a final-rule exception this turn --
    both look identical to this function: final_fields has no costFinalSar."""
    fields = ces._resolve_display_final({}, v1_total=100.0)
    assert fields["displayCostSar"] == 100.0
    assert fields["displayCostSource"] == "v1"
    assert fields["displayCostFallbackReason"] == [
        "cost_final_unavailable_display_fallback_to_v1"
    ]


# ---- _recompute_display_cost_for_case ----------------------------------------

def test_recompute_display_cost_for_case_final_success():
    # hours=5, lineCostSar=550.0 -> case_factor = 550.0 / (100 * 5) = 1.1, recovered
    # by _case_factor_from_items from this already-priced v1 item.
    image1 = _FakeImageRef(
        "img1",
        [_item(
            damageType="dent", part="fender", severity="moderate",
            hours=5, lineCostSar=550.0,
        )],
    )
    case_ref = _FakeCaseRef("case1", [image1])

    fields = ces._recompute_display_cost_for_case(case_ref, v1_total=550.0)

    assert fields["displayCostSource"] == "final"
    assert fields["displayCostSar"] == fields["costFinalSar"]
    # "fender" prices off cost_v2's fender_merged row (6.25h), not v1's own fender
    # row (5h) -- proves this is really the final rule's number, not v1's.
    assert fields["costFinalSar"] == round(6.25 * 100 * 1.1, 2)
    assert len(fields["costFinalLines"]) == 1


def test_recompute_display_cost_for_case_excludes_removed_items():
    image1 = _FakeImageRef(
        "img1",
        [
            _item(
                damageType="dent", part="fender", severity="moderate",
                hours=5, lineCostSar=500.0,
            ),
            _item(
                damageType="dent", part="hood", severity="severe",
                hours=5, lineCostSar=500.0, removedByAdmin=True,
            ),
        ],
    )
    case_ref = _FakeCaseRef("case1", [image1])

    fields = ces._recompute_display_cost_for_case(case_ref, v1_total=500.0)

    assert len(fields["costFinalLines"]) == 1
    assert fields["costFinalLines"][0]["panel_id"].endswith("fender")


def test_recompute_display_cost_for_case_final_exception_falls_back_to_v1(monkeypatch):
    """A final-rule failure for this case (e.g. a bad detection the engine rejects)
    must fall back to v1's total for THIS case, same contract _safe_cost_final
    already guarantees -- this just confirms the recompute wrapper preserves it."""

    def _boom(*args, **kwargs):
        raise RuntimeError("simulated final-rule failure")

    monkeypatch.setattr(ces, "_compute_cost_final", _boom)
    image1 = _FakeImageRef(
        "img1",
        [_item(
            damageType="dent", part="fender", severity="moderate",
            hours=5, lineCostSar=350.0,
        )],
    )
    case_ref = _FakeCaseRef("case1", [image1])

    fields = ces._recompute_display_cost_for_case(case_ref, v1_total=321.0)

    assert fields["displayCostSar"] == 321.0
    assert fields["displayCostSource"] == "v1"
    assert fields["displayCostFallbackReason"] == [
        "cost_final_unavailable_display_fallback_to_v1"
    ]


def test_recompute_display_cost_for_case_no_active_items_is_a_valid_zero():
    """No images, or every item removedByAdmin, means zero detections go into the
    final-rule engine -- that's a legitimate answer of 0 SAR (nothing left to
    charge for), not a failure, so this does NOT fall back to the v1 total."""
    case_ref = _FakeCaseRef("case_old", [])

    fields = ces._recompute_display_cost_for_case(case_ref, v1_total=50.0)

    assert fields["displayCostSource"] == "final"
    assert fields["displayCostSar"] == 0.0
    assert fields["costFinalLines"] == []


# ---- _recalculate_admin_totals: display is the final rule, storage is v1 ------

def test_recalculate_admin_totals_display_is_final(monkeypatch):
    monkeypatch.setattr(ces, "calibrate_total", lambda x: x)

    image1 = _FakeImageRef(
        "img1",
        [_item(
            damageType="dent", part="fender", severity="moderate",
            hours=5, lineCostSar=350.0,
        )],
    )
    case_ref = _FakeCaseRef("case1", [image1])

    result = ces._recalculate_admin_totals(case_ref, image1)

    assert result["caseTotalSar"] == 350.0
    assert result["displayCostSource"] == "final"
    assert result["displayCostSar"] != 350.0  # the final rule's own number, not v1's sum

    final_update = case_ref.updates[-1]
    # Storage keeps writing the v1 numbers exactly as before the final rule existed
    # -- only displayCostSar/displayCostSource reflect it now.
    assert final_update["estimatedCostSar"] == 350.0
    assert "calibratedEstimatedCostSar" in final_update
    assert final_update["displayCostSource"] == "final"
