"""Shared fixtures: the fixed 'today', the loaded settings and the two sample enquiries."""

from __future__ import annotations

from collections.abc import Callable
from datetime import date
from typing import Any

import pytest

from fzulg_draft.records.enquiry import Enquiry, validate_enquiry
from fzulg_draft.rules.rules_loader import DEFAULT_CONFIG_DIR, Settings, load_settings
from fzulg_draft.samples import load_sample

TODAY = date(2026, 12, 8)


@pytest.fixture
def today() -> date:
    return TODAY


@pytest.fixture(scope="session")
def settings() -> Settings:
    return load_settings(DEFAULT_CONFIG_DIR)


@pytest.fixture
def musterfeld() -> Enquiry:
    return validate_enquiry(load_sample("musterfeld"), today=TODAY)


@pytest.fixture
def website() -> Enquiry:
    return validate_enquiry(load_sample("website"), today=TODAY)


@pytest.fixture
def make_enquiry() -> Callable[..., Enquiry]:
    """Build an enquiry from a sample with some fields changed: make_enquiry(employees=250)."""

    def _make(sample: str = "musterfeld", **changes: Any) -> Enquiry:
        return validate_enquiry({**load_sample(sample), **changes}, today=TODAY)

    return _make
