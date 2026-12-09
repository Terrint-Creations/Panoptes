"""Keep the test suite out of the user's real Panoptes folder: its log and the search-engine health it learns."""
import logging

import pytest


@pytest.fixture(autouse=True, scope="session")
def _private_log(tmp_path_factory):
    log = logging.getLogger("panoptes")
    if not log.handlers:          # engine.file_logger() adds the real log file only when there is no handler yet
        h = logging.FileHandler(tmp_path_factory.mktemp("logs") / "panoptes.log", encoding="utf-8")
        log.addHandler(h)
        log.setLevel(logging.INFO)
    yield


@pytest.fixture(autouse=True)
def _private_search_health(tmp_path, monkeypatch):
    import panoptes.search as search
    monkeypatch.setattr(search, "_health_file", lambda: tmp_path / "search-health.json")
    yield
