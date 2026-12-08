"""The SQLite store: what goes in comes out, newest first, and old enquiries still load next year."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path

import pytest

from fzulg_draft.records.database import EnquiryStore
from fzulg_draft.records.enquiry import Enquiry, validate_enquiry
from fzulg_draft.samples import load_sample

NOW = datetime(2026, 12, 8, 9, 30, tzinfo=UTC)


@pytest.fixture
def store(tmp_path: Path) -> EnquiryStore:
    return EnquiryStore(tmp_path / "data" / "enquiries.sqlite3")


def test_add_then_get_returns_the_same_enquiry(store: EnquiryStore, musterfeld: Enquiry) -> None:
    enquiry_id = store.add(musterfeld, now=NOW)
    stored = store.get(enquiry_id)
    assert stored is not None
    assert stored.id == enquiry_id
    assert stored.created_at == NOW
    assert stored.enquiry == musterfeld


def test_get_unknown_id_is_none(store: EnquiryStore) -> None:
    assert store.get(999) is None


def test_list_is_newest_first(store: EnquiryStore, musterfeld: Enquiry, website: Enquiry) -> None:
    older = store.add(website, now=NOW - timedelta(days=1))
    newer = store.add(musterfeld, now=NOW)
    oldest = store.add(website, now=NOW - timedelta(days=2))  # added last, but created earliest
    assert [stored.id for stored in store.list()] == [newer, older, oldest]


def test_list_orders_across_time_zones(store: EnquiryStore, musterfeld: Enquiry) -> None:
    berlin = timezone(timedelta(hours=1))
    earlier = store.add(musterfeld, now=datetime(2026, 12, 8, 10, 0, tzinfo=berlin))  # 09:00 UTC
    later = store.add(musterfeld, now=datetime(2026, 12, 8, 9, 30, tzinfo=UTC))
    assert [stored.id for stored in store.list()] == [later, earlier]


def test_empty_store_lists_nothing(store: EnquiryStore) -> None:
    assert store.list() == []


def test_naive_now_is_rejected(store: EnquiryStore, musterfeld: Enquiry) -> None:
    with pytest.raises(ValueError, match="time zone"):
        store.add(musterfeld, now=datetime(2026, 12, 8, 9, 30))


def test_data_survives_a_new_store_object(tmp_path: Path, make_enquiry: Callable[..., Enquiry]) -> None:
    path = tmp_path / "enquiries.sqlite3"
    enquiry = make_enquiry(employees=250)
    enquiry_id = EnquiryStore(path).add(enquiry, now=NOW)
    stored = EnquiryStore(path).get(enquiry_id)
    assert stored is not None
    assert stored.enquiry == enquiry


def test_enquiry_stored_last_year_still_loads(store: EnquiryStore) -> None:
    """Review Focus 5: the claim-year window is checked against created_at, not against today's date."""
    data = {**load_sample("musterfeld"), "project_start": "2028-01-01", "claim_years": [2029]}
    enquiry = validate_enquiry(data, today=date(2030, 1, 1))
    enquiry_id = store.add(enquiry, now=datetime(2030, 1, 1, tzinfo=UTC))
    stored = store.get(enquiry_id)
    assert stored is not None
    assert stored.enquiry.claim_years == (2029,)
    assert [s.id for s in store.list()] == [enquiry_id]
