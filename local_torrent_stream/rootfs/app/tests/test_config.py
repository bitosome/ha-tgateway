from __future__ import annotations

import json

from tstreamer.config import CleanupSettings, load_settings, save_cleanup_settings


def test_web_ui_cleanup_settings_survive_restart(tmp_path):
    options_path = tmp_path / "options.json"
    download_path = tmp_path / "torrents"
    state_path = tmp_path / "state"
    options_path.write_text(
        json.dumps(
            {
                "download_path": str(download_path),
                "state_path": str(state_path),
                "max_cache_gb": 50,
                "cleanup_after_hours": 24,
                "auth_enabled": False,
            }
        ),
        encoding="utf-8",
    )
    settings = load_settings(options_path)

    save_cleanup_settings(
        settings, CleanupSettings(max_cache_gb=80, cleanup_after_hours=6)
    )
    restarted = load_settings(options_path)

    assert restarted.max_cache_gb == 80
    assert restarted.cleanup_after_hours == 6


def test_invalid_web_ui_cleanup_settings_are_ignored(tmp_path):
    options_path = tmp_path / "options.json"
    state_path = tmp_path / "state"
    state_path.mkdir()
    (state_path / "ui_settings.json").write_text(
        '{"max_cache_gb": 0, "cleanup_after_hours": 0}', encoding="utf-8"
    )
    options_path.write_text(
        json.dumps(
            {
                "download_path": str(tmp_path / "torrents"),
                "state_path": str(state_path),
                "max_cache_gb": 40,
                "cleanup_after_hours": 18,
                "auth_enabled": False,
            }
        ),
        encoding="utf-8",
    )

    settings = load_settings(options_path)

    assert settings.max_cache_gb == 40
    assert settings.cleanup_after_hours == 18
