import tempfile
from pathlib import Path

import pytest

from m365insights.platform.storage.db import Database


@pytest.fixture()
def db(tmp_path):
    database = Database(str(tmp_path / "test.db"))
    database.migrate()
    return database
