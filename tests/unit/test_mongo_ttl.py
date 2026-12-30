"""Unit tests for MongoDB TTL index management."""

from unittest.mock import MagicMock, patch

from pymongo import ASCENDING

from app.database.mongo import _ensure_ttl_index, _get_ttl_policy


def test_ttl_policies_match_collection_fields():
    with patch("app.database.mongo.settings") as mock_settings:
        mock_settings.AUDIT_LOG_RETENTION_DAYS = 180
        mock_settings.NOTIFICATION_LOG_RETENTION_DAYS = 90

        assert _get_ttl_policy("audit_logs") == ("created_at", 180)
        assert _get_ttl_policy("attendance_audit_history") == ("created_at", 180)
        assert _get_ttl_policy("holiday_audit_history") == ("created_at", 180)
        assert _get_ttl_policy("online_classroom_audit_logs") == ("created_at", 180)
        assert _get_ttl_policy("absence_notification_logs") == ("sent_at", 90)
        assert _get_ttl_policy("other_collection") is None


def test_ensure_ttl_index_creates_new_index():
    col = MagicMock()
    col.name = "audit_logs"
    col.index_information.return_value = {}

    _ensure_ttl_index(col, "created_at", 180)

    col.create_index.assert_called_once_with(
        [("created_at", ASCENDING)],
        name="ttl_created_at",
        expireAfterSeconds=180 * 86_400,
    )
    col.database.command.assert_not_called()


def test_ensure_ttl_index_updates_existing_when_retention_changes():
    col = MagicMock()
    col.name = "absence_notification_logs"
    col.index_information.return_value = {
        "ttl_sent_at": {"expireAfterSeconds": 180 * 86_400}
    }

    _ensure_ttl_index(col, "sent_at", 90)

    col.create_index.assert_not_called()
    col.database.command.assert_called_once_with(
        {
            "collMod": "absence_notification_logs",
            "index": {
                "name": "ttl_sent_at",
                "expireAfterSeconds": 90 * 86_400,
            },
        }
    )


def test_ensure_ttl_index_skips_when_already_matching():
    col = MagicMock()
    col.name = "audit_logs"
    col.index_information.return_value = {
        "ttl_created_at": {"expireAfterSeconds": 180 * 86_400}
    }

    _ensure_ttl_index(col, "created_at", 180)

    col.create_index.assert_not_called()
    col.database.command.assert_not_called()


def test_ensure_ttl_index_disabled_when_non_positive():
    col = MagicMock()
    _ensure_ttl_index(col, "created_at", 0)
    col.index_information.assert_not_called()
    col.create_index.assert_not_called()
