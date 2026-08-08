from __future__ import annotations

from tstreamer.config import Settings
from tstreamer.engine import TorrentManager


class Session:
    def __init__(self):
        self.extensions = []

    def add_extension(self, name):
        self.extensions.append(name)


class LT:
    def __init__(self):
        self.calls = []

    def session(self, settings, **kwargs):
        self.calls.append((settings, kwargs))
        return Session()


def make_manager(enable_pex: bool):
    manager = TorrentManager.__new__(TorrentManager)
    manager.settings = Settings(enable_pex=enable_pex)
    manager.lt = LT()
    return manager


def test_pex_uses_libtorrent_default_plugins():
    manager = make_manager(True)
    session = manager._create_session()
    settings, kwargs = manager.lt.calls[0]
    assert "enable_pex" not in settings
    assert kwargs == {}
    assert session.extensions == []


def test_disabling_pex_keeps_metadata_extension():
    manager = make_manager(False)
    session = manager._create_session()
    settings, kwargs = manager.lt.calls[0]
    assert "enable_pex" not in settings
    assert kwargs == {"flags": 0}
    assert session.extensions == ["ut_metadata", "smart_ban"]
