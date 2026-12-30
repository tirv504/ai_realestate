import pytest

import contact_safety


@pytest.fixture(autouse=True)
def temp_contact_db(tmp_path, monkeypatch):
    """Keep tests away from the real do-not-contact list."""
    monkeypatch.setattr(contact_safety, "DB_PATH", tmp_path / "contact_safety.db")
