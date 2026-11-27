from datetime import UTC, datetime, timedelta

import pytest

from smart_campus.snowflake_ci import clone_name, source_name, stale_clones


def test_clone_name_is_upper_cased():
    assert clone_name("smart_campus_ci_123_1") == "SMART_CAMPUS_CI_123_1"


@pytest.mark.parametrize("bad", ["SMART_CAMPUS", "SMART_CAMPUS_CI_", "PROD_CI_1", "SMART_CAMPUS_CI_1; drop database x"])
def test_clone_name_refuses_anything_but_ci_clones(bad):
    with pytest.raises(SystemExit):
        clone_name(bad)


def test_source_cannot_be_a_clone_or_injection():
    assert source_name("smart_campus") == "SMART_CAMPUS"
    for bad in ["SMART_CAMPUS_CI_1", "x; drop database smart_campus", ""]:
        with pytest.raises(SystemExit):
            source_name(bad)


def test_stale_clones_only_old_ci_clones_owned_by_ci():
    now = datetime(2026, 11, 26, 12, tzinfo=UTC)
    old, new = now - timedelta(hours=7), now - timedelta(minutes=5)
    rows = [
        {"name": "SMART_CAMPUS_CI_1_1", "owner": "CI_RUNNER", "created_on": old},
        {"name": "SMART_CAMPUS_CI_2_1", "owner": "CI_RUNNER", "created_on": new},
        {"name": "SMART_CAMPUS_CI_3_1", "owner": "ACCOUNTADMIN", "created_on": old},
        {"name": "SMART_CAMPUS", "owner": "CI_RUNNER", "created_on": old},
    ]
    assert stale_clones(rows, timedelta(hours=6), now, "CI_RUNNER") == ["SMART_CAMPUS_CI_1_1"]
