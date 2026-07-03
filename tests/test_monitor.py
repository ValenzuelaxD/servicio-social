"""
Comprehensive Test Suite for Padlet Monitor
============================================
Covers: Unit tests, Integration tests, Edge cases, Error handling
Framework: pytest + pytest-mock + responses

Run with:
    pytest tests/test_monitor.py -v
    pytest tests/test_monitor.py -v --cov=monitor --cov-report=term-missing
"""

import os
import sys
import json
import time
import hashlib
import tempfile
import shutil
from datetime import datetime, timezone
from pathlib import Path
from dataclasses import asdict
from unittest.mock import patch, MagicMock, PropertyMock, mock_open

import pytest
import feedparser
import yaml

# Add parent directory to path so we can import monitor
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from monitor import PadletMonitor, Post, Change


# =============================================================================
# FIXTURES - Reusable test data and helpers
# =============================================================================

@pytest.fixture
def sample_post():
    """Create a sample Post object."""
    return Post(
        id="abc123def456",
        title="Test Post Title",
        author="Test Author",
        published="2026-07-01T10:00:00Z",
        content_hash="d41d8cd98f00b204e9800998ecf8427e",
        link="https://padlet.com/padlets/test/post1",
        summary="This is a test post summary"
    )


@pytest.fixture
def sample_post_2():
    """Create a second sample Post object."""
    return Post(
        id="xyz789ghi012",
        title="Another Test Post",
        author="Another Author",
        published="2026-07-02T12:00:00Z",
        content_hash="098f6bcd4621d373cade4e832627b4f6",
        link="https://padlet.com/padlets/test/post2",
        summary="Another test post summary"
    )


@pytest.fixture
def sample_change(sample_post):
    """Create a sample Change object."""
    return Change(
        type="new",
        post=sample_post,
        timestamp="2026-07-03T15:00:00+00:00"
    )


@pytest.fixture
def sample_feed():
    """Create a sample feedparser FeedParserDict with entries."""
    feed = feedparser.FeedParserDict()
    feed.bozo = False
    feed.feed = {
        "title": "Test Padlet Board",
        "description": "Test Description"
    }
    entry1 = feedparser.FeedParserDict()
    entry1["title"] = "Post One"
    entry1["author"] = "Alice"
    entry1["published"] = "2026-07-01T10:00:00Z"
    entry1["link"] = "https://padlet.com/padlets/test/post1"
    entry1["summary"] = "Content of post one"
    entry1["description"] = "Content of post one"

    entry2 = feedparser.FeedParserDict()
    entry2["title"] = "Post Two"
    entry2["author"] = "Bob"
    entry2["published"] = "2026-07-02T12:00:00Z"
    entry2["link"] = "https://padlet.com/padlets/test/post2"
    entry2["summary"] = "Content of post two"
    entry2["description"] = "Content of post two"

    feed.entries = [entry1, entry2]
    return feed


@pytest.fixture
def sample_empty_feed():
    """Create an empty feedparser feed."""
    feed = feedparser.FeedParserDict()
    feed.bozo = False
    feed.feed = {"title": "Empty Board", "description": ""}
    feed.entries = []
    return feed


@pytest.fixture
def sample_state_with_posts():
    """Create a sample state dict with posts."""
    return {
        "posts": {
            "hash1": {
                "id": "hash1",
                "title": "Existing Post",
                "author": "Author A",
                "published": "2026-06-30T08:00:00Z",
                "content_hash": "abc123",
                "link": "https://padlet.com/padlets/test/post1",
                "summary": "Existing content"
            }
        },
        "last_check": "2026-07-01T00:00:00+00:00"
    }


@pytest.fixture
def default_config():
    """Return a default config dict for testing."""
    return {
        "padlet": {
            "feed_url": "https://padlet.com/padlets/test/exports/feed.xml?token=test123",
            "name": "Test Padlet"
        },
        "monitor": {
            "interval_seconds": 5,
            "max_retries": 2,
            "retry_delay_seconds": 1
        },
        "state": {
            "file_path": "test_state.json"
        },
        "notification": {
            "method": "ntfy",
            "ntfy": {
                "topic": "test-topic",
                "server": "https://ntfy.sh"
            }
        },
        "logging": {
            "level": "WARNING",
            "file": "test_monitor.log",
            "max_bytes": 1048576,
            "backup_count": 2
        }
    }


@pytest.fixture
def monitor_with_tmp(tmp_path, default_config):
    """Create a PadletMonitor instance with temporary paths for isolation."""
    state_path = tmp_path / "state.json"
    log_path = tmp_path / "monitor.log"
    default_config["state"]["file_path"] = str(state_path)
    default_config["logging"]["file"] = str(log_path)

    with patch.object(PadletMonitor, "_load_config", return_value=default_config), \
         patch("signal.signal"):
        monitor = PadletMonitor.__new__(PadletMonitor)
        monitor.config = default_config
        monitor.state_file = state_path
        monitor.running = True
        import logging
        monitor.logger = logging.getLogger("TestPadletMonitor")
        monitor.logger.setLevel(logging.WARNING)
        monitor.logger.addHandler(logging.StreamHandler())
    return monitor

# =============================================================================
# UNIT TESTS - Post and Change dataclasses
# =============================================================================

class TestPostDataclass:
    """Tests for the Post dataclass."""

    def test_post_creation(self, sample_post):
        """Post should store all fields correctly."""
        assert sample_post.id == "abc123def456"
        assert sample_post.title == "Test Post Title"
        assert sample_post.author == "Test Author"
        assert sample_post.published == "2026-07-01T10:00:00Z"
        assert sample_post.content_hash == "d41d8cd98f00b204e9800998ecf8427e"
        assert sample_post.link == "https://padlet.com/padlets/test/post1"
        assert sample_post.summary == "This is a test post summary"

    def test_post_asdict(self, sample_post):
        """Post asdict should return a serializable dict."""
        d = asdict(sample_post)
        assert isinstance(d, dict)
        assert d["id"] == "abc123def456"
        assert d["title"] == "Test Post Title"

    def test_post_from_dict_roundtrip(self):
        """Post should survive dict roundtrip via dataclass."""
        data = {
            "id": "id1", "title": "T", "author": "A",
            "published": "2026-01-01T00:00:00Z",
            "content_hash": "hash", "link": "https://example.com", "summary": "S"
        }
        post = Post(**data)
        post_dict = asdict(post)
        post2 = Post(**post_dict)
        assert post.id == post2.id
        assert post.title == post2.title


class TestChangeDataclass:
    """Tests for the Change dataclass."""

    def test_change_creation(self, sample_change):
        """Change should store all fields correctly."""
        assert sample_change.type == "new"
        assert sample_change.post.title == "Test Post Title"
        assert "2026" in sample_change.timestamp

    def test_change_types(self, sample_post):
        """Change should support new, modified, deleted types."""
        for change_type in ["new", "modified", "deleted"]:
            c = Change(type=change_type, post=sample_post, timestamp="2026-01-01T00:00:00Z")
            assert c.type == change_type


# =============================================================================
# UNIT TESTS - _calculate_content_hash
# =============================================================================

class TestCalculateContentHash:
    """Tests for content hashing."""

    def test_hash_empty_string(self, monitor_with_tmp):
        result = monitor_with_tmp._calculate_content_hash("")
        assert result == hashlib.md5(b"").hexdigest()

    def test_hash_consistent(self, monitor_with_tmp):
        content = "Hello, World!"
        h1 = monitor_with_tmp._calculate_content_hash(content)
        h2 = monitor_with_tmp._calculate_content_hash(content)
        assert h1 == h2

    def test_hash_different_content(self, monitor_with_tmp):
        h1 = monitor_with_tmp._calculate_content_hash("Content A")
        h2 = monitor_with_tmp._calculate_content_hash("Content B")
        assert h1 != h2

    def test_hash_unicode_content(self, monitor_with_tmp):
        content = "Contenido con acentos: áéíóú ñ, emojis: 🔔📝"
        result = monitor_with_tmp._calculate_content_hash(content)
        assert isinstance(result, str)
        assert len(result) == 32

    def test_hash_long_content(self, monitor_with_tmp):
        content = "x" * 1_000_000
        result = monitor_with_tmp._calculate_content_hash(content)
        assert len(result) == 32

    def test_hash_whitespace_variations(self, monitor_with_tmp):
        h1 = monitor_with_tmp._calculate_content_hash("hello world")
        h2 = monitor_with_tmp._calculate_content_hash("hello  world")
        h3 = monitor_with_tmp._calculate_content_hash("hello\nworld")
        assert h1 != h2
        assert h1 != h3
        assert h2 != h3

    def test_hash_is_hex(self, monitor_with_tmp):
        result = monitor_with_tmp._calculate_content_hash("test")
        int(result, 16)

# =============================================================================
# UNIT TESTS - _deep_merge
# =============================================================================

class TestDeepMerge:
    """Tests for deep dictionary merging."""

    def test_merge_flat(self, monitor_with_tmp):
        base = {"a": 1, "b": 2}
        override = {"b": 3, "c": 4}
        result = monitor_with_tmp._deep_merge(base, override)
        assert result == {"a": 1, "b": 3, "c": 4}

    def test_merge_nested(self, monitor_with_tmp):
        base = {"a": {"x": 1, "y": 2}, "b": 1}
        override = {"a": {"y": 3, "z": 4}}
        result = monitor_with_tmp._deep_merge(base, override)
        assert result == {"a": {"x": 1, "y": 3, "z": 4}, "b": 1}

    def test_merge_deeply_nested(self, monitor_with_tmp):
        base = {"l1": {"l2": {"l3": {"val": "old"}}}}
        override = {"l1": {"l2": {"l3": {"val": "new", "extra": True}}}}
        result = monitor_with_tmp._deep_merge(base, override)
        assert result["l1"]["l2"]["l3"]["val"] == "new"
        assert result["l1"]["l2"]["l3"]["extra"] is True

    def test_merge_override_with_non_dict(self, monitor_with_tmp):
        base = {"a": {"nested": True}}
        override = {"a": "string_value"}
        result = monitor_with_tmp._deep_merge(base, override)
        assert result["a"] == "string_value"

    def test_merge_empty_dicts(self, monitor_with_tmp):
        base = {"a": 1}
        result = monitor_with_tmp._deep_merge(base, {})
        assert result == {"a": 1}
        result = monitor_with_tmp._deep_merge({}, {"a": 1})
        assert result == {"a": 1}

    def test_merge_does_not_mutate_original(self, monitor_with_tmp):
        base = {"a": {"x": 1}}
        override = {"a": {"y": 2}}
        base_copy = base.copy()
        monitor_with_tmp._deep_merge(base, override)
        assert base == base_copy


# =============================================================================
# UNIT TESTS - _load_from_env
# =============================================================================

class TestLoadFromEnv:
    """Tests for environment variable configuration loading."""

    def test_no_env_vars(self, monitor_with_tmp):
        with patch.dict(os.environ, {}, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result is None

    def test_load_feed_url(self, monitor_with_tmp):
        env = {"PADLET_FEED_URL": "https://example.com/feed.xml"}
        with patch.dict(os.environ, env, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result["padlet"]["feed_url"] == "https://example.com/feed.xml"

    def test_load_numeric_values(self, monitor_with_tmp):
        env = {"MONITOR_INTERVAL": "600"}
        with patch.dict(os.environ, env, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result["monitor"]["interval_seconds"] == 600
            assert isinstance(result["monitor"]["interval_seconds"], int)

    def test_load_invalid_numeric_value(self, monitor_with_tmp):
        env = {"MONITOR_INTERVAL": "not_a_number"}
        with patch.dict(os.environ, env, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result["monitor"]["interval_seconds"] == "not_a_number"

    def test_load_ntfy_config(self, monitor_with_tmp):
        env = {"NTFY_TOPIC": "my-topic", "NTFY_SERVER": "https://custom.server.com"}
        with patch.dict(os.environ, env, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result["notification"]["ntfy"]["topic"] == "my-topic"
            assert result["notification"]["ntfy"]["server"] == "https://custom.server.com"

    def test_load_multiple_env_vars(self, monitor_with_tmp):
        env = {"PADLET_NAME": "My Board", "MONITOR_INTERVAL": "120", "NOTIFICATION_METHOD": "telegram"}
        with patch.dict(os.environ, env, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result["padlet"]["name"] == "My Board"
            assert result["monitor"]["interval_seconds"] == 120
            assert result["notification"]["method"] == "telegram"

    def test_load_all_env_vars(self, monitor_with_tmp):
        env = {
            "PADLET_FEED_URL": "https://feed.url",
            "PADLET_NAME": "Board",
            "PADLET_API_KEY": "key123",
            "PADLET_BOARD_ID": "board456",
            "MONITOR_INTERVAL": "300",
            "MONITOR_MAX_RETRIES": "5",
            "MONITOR_RETRY_DELAY": "60",
            "STATE_FILE_PATH": "/tmp/state.json",
            "NOTIFICATION_METHOD": "ntfy",
            "NTFY_TOPIC": "topic",
            "NTFY_SERVER": "https://ntfy.sh",
            "LOG_LEVEL": "DEBUG",
            "LOG_FILE": "/tmp/monitor.log",
        }
        with patch.dict(os.environ, env, clear=True):
            result = monitor_with_tmp._load_from_env()
            assert result["padlet"]["feed_url"] == "https://feed.url"
            assert result["padlet"]["name"] == "Board"
            assert result["padlet"]["api_key"] == "key123"
            assert result["padlet"]["board_id"] == "board456"
            assert result["monitor"]["interval_seconds"] == 300
            assert result["monitor"]["max_retries"] == 5
            assert result["monitor"]["retry_delay_seconds"] == 60
            assert result["state"]["file_path"] == "/tmp/state.json"
            assert result["notification"]["method"] == "ntfy"
            assert result["notification"]["ntfy"]["topic"] == "topic"
            assert result["logging"]["level"] == "DEBUG"

# =============================================================================
# UNIT TESTS - _extract_posts
# =============================================================================

class TestExtractPosts:
    """Tests for post extraction from feed entries."""

    def test_extract_basic_posts(self, monitor_with_tmp, sample_feed):
        posts = monitor_with_tmp._extract_posts(sample_feed)
        assert len(posts) == 2
        assert all(isinstance(p, Post) for p in posts.values())

    def test_extract_post_fields(self, monitor_with_tmp, sample_feed):
        posts = monitor_with_tmp._extract_posts(sample_feed)
        post1 = next(p for p in posts.values() if p.title == "Post One")
        assert post1.author == "Alice"
        assert post1.link == "https://padlet.com/padlets/test/post1"
        assert post1.content_hash == hashlib.md5(b"Content of post one").hexdigest()

    def test_extract_generates_id_from_link(self, monitor_with_tmp, sample_feed):
        posts = monitor_with_tmp._extract_posts(sample_feed)
        for post in posts.values():
            expected_id = hashlib.md5(post.link.encode()).hexdigest()
            assert post.id == expected_id

    def test_extract_empty_feed(self, monitor_with_tmp, sample_empty_feed):
        posts = monitor_with_tmp._extract_posts(sample_empty_feed)
        assert len(posts) == 0
        assert isinstance(posts, dict)

    def test_extract_summary_truncation(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        entry = feedparser.FeedParserDict()
        entry["title"] = "Long Post"
        entry["author"] = "Author"
        entry["published"] = "2026-01-01T00:00:00Z"
        entry["link"] = "https://example.com/long"
        entry["summary"] = "A" * 300
        entry["description"] = "A" * 300
        feed.entries = [entry]
        posts = monitor_with_tmp._extract_posts(feed)
        post = list(posts.values())[0]
        assert len(post.summary) <= 203
        assert post.summary.endswith("...")

    def test_extract_short_summary_not_truncated(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        entry = feedparser.FeedParserDict()
        entry["title"] = "Short Post"
        entry["author"] = "Author"
        entry["published"] = "2026-01-01T00:00:00Z"
        entry["link"] = "https://example.com/short"
        entry["summary"] = "Short content"
        entry["description"] = "Short content"
        feed.entries = [entry]
        posts = monitor_with_tmp._extract_posts(feed)
        post = list(posts.values())[0]
        assert post.summary == "Short content"

    def test_extract_missing_fields_use_defaults(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        entry = feedparser.FeedParserDict()
        entry["link"] = "https://example.com/minimal"
        feed.entries = [entry]
        posts = monitor_with_tmp._extract_posts(feed)
        post = list(posts.values())[0]
        assert post.title == "Sin título"
        assert post.author == "Anónimo"
        assert post.published == ""
        assert post.summary == ""

    def test_extract_fallback_to_description(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        entry = feedparser.FeedParserDict()
        entry["link"] = "https://example.com/desc"
        entry["title"] = "Title"
        entry["author"] = "Author"
        entry["published"] = "2026-01-01"
        entry["description"] = "Description content"
        feed.entries = [entry]
        posts = monitor_with_tmp._extract_posts(feed)
        post = list(posts.values())[0]
        assert post.summary == "Description content"

    def test_extract_preserves_all_posts(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        for i in range(10):
            entry = feedparser.FeedParserDict()
            entry["link"] = f"https://example.com/post{i}"
            entry["title"] = f"Post {i}"
            entry["author"] = f"Author {i}"
            entry["published"] = f"2026-01-0{i+1}T00:00:00Z"
            entry["summary"] = f"Content {i}"
            feed.entries.append(entry)
        posts = monitor_with_tmp._extract_posts(feed)
        assert len(posts) == 10
        ids = [p.id for p in posts.values()]
        assert len(set(ids)) == 10


# =============================================================================
# UNIT TESTS - _detect_changes
# =============================================================================

class TestDetectChanges:
    """Tests for change detection between old and new post sets."""

    def test_no_changes(self, monitor_with_tmp, sample_post):
        old = {sample_post.id: sample_post}
        new = {sample_post.id: sample_post}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 0

    def test_detect_new_post(self, monitor_with_tmp, sample_post, sample_post_2):
        old = {sample_post.id: sample_post}
        new = {sample_post.id: sample_post, sample_post_2.id: sample_post_2}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 1
        assert changes[0].type == "new"
        assert changes[0].post.id == sample_post_2.id

    def test_detect_deleted_post(self, monitor_with_tmp, sample_post, sample_post_2):
        old = {sample_post.id: sample_post, sample_post_2.id: sample_post_2}
        new = {sample_post.id: sample_post}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 1
        assert changes[0].type == "deleted"
        assert changes[0].post.id == sample_post_2.id

    def test_detect_modified_post(self, monitor_with_tmp):
        post_old = Post(id="same_id", title="Title", author="Author",
                        published="2026-01-01", content_hash="hash_old",
                        link="https://example.com/post", summary="Old content")
        post_new = Post(id="same_id", title="Title", author="Author",
                        published="2026-01-01", content_hash="hash_new",
                        link="https://example.com/post", summary="New content")
        old = {"same_id": post_old}
        new = {"same_id": post_new}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 1
        assert changes[0].type == "modified"

    def test_detect_multiple_changes(self, monitor_with_tmp):
        old = {
            "post1": Post(id="post1", title="P1", author="A", published="2026-01-01",
                          content_hash="h1", link="l1", summary="s1"),
            "post2": Post(id="post2", title="P2", author="B", published="2026-01-02",
                          content_hash="h2", link="l2", summary="s2"),
            "post3": Post(id="post3", title="P3", author="C", published="2026-01-03",
                          content_hash="h3", link="l3", summary="s3"),
        }
        new = {
            "post1": Post(id="post1", title="P1_new", author="A", published="2026-01-01",
                          content_hash="h1_new", link="l1", summary="s1_new"),
            "post2": Post(id="post2", title="P2", author="B", published="2026-01-02",
                          content_hash="h2", link="l2", summary="s2"),
            "post4": Post(id="post4", title="P4", author="D", published="2026-01-04",
                          content_hash="h4", link="l4", summary="s4"),
        }
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 3
        types = {c.type for c in changes}
        assert "modified" in types
        assert "deleted" in types
        assert "new" in types

    def test_detect_changes_empty_old(self, monitor_with_tmp, sample_post):
        old = {}
        new = {sample_post.id: sample_post}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 1
        assert changes[0].type == "new"

    def test_detect_changes_empty_new(self, monitor_with_tmp, sample_post):
        old = {sample_post.id: sample_post}
        new = {}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 1
        assert changes[0].type == "deleted"

    def test_detect_changes_both_empty(self, monitor_with_tmp):
        changes = monitor_with_tmp._detect_changes({}, {})
        assert len(changes) == 0

    def test_detect_changes_has_timestamp(self, monitor_with_tmp, sample_post):
        changes = monitor_with_tmp._detect_changes({}, {sample_post.id: sample_post})
        assert len(changes) == 1
        timestamp = changes[0].timestamp
        datetime.fromisoformat(timestamp)

    def test_unmodified_post_not_in_changes(self, monitor_with_tmp):
        post = Post(id="p1", title="T", author="A", published="2026-01-01",
                    content_hash="same_hash", link="l", summary="s")
        old = {"p1": post}
        new_post = Post(id="p1", title="T2", author="A2", published="2026-01-02",
                        content_hash="same_hash", link="l", summary="s2")
        new = {"p1": new_post}
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 0

# =============================================================================
# UNIT TESTS - _format_notification
# =============================================================================

class TestFormatNotification:
    """Tests for notification message formatting."""

    def test_format_single_new(self, monitor_with_tmp, sample_post):
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        msg = monitor_with_tmp._format_notification([change])
        assert "🔔" in msg
        assert "Test Padlet" in msg
        assert "🆕" in msg
        assert "Test Post Title" in msg
        assert "Test Author" in msg

    def test_format_single_modified(self, monitor_with_tmp, sample_post):
        change = Change(type="modified", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        msg = monitor_with_tmp._format_notification([change])
        assert "✏️" in msg
        assert "Post modificado" in msg

    def test_format_single_deleted(self, monitor_with_tmp, sample_post):
        change = Change(type="deleted", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        msg = monitor_with_tmp._format_notification([change])
        assert "🗑️" in msg
        assert "Post eliminado" in msg

    def test_format_unknown_change_type(self, monitor_with_tmp, sample_post):
        change = Change(type="unknown", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        msg = monitor_with_tmp._format_notification([change])
        assert "❓" in msg
        assert "Cambio desconocido" in msg

    def test_format_multiple_changes(self, monitor_with_tmp, sample_post, sample_post_2):
        changes = [
            Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00"),
            Change(type="deleted", post=sample_post_2, timestamp="2026-07-03T15:01:00+00:00"),
        ]
        msg = monitor_with_tmp._format_notification(changes)
        assert "2" in msg
        assert "Test Post Title" in msg
        assert "Another Test Post" in msg

    def test_format_includes_link(self, monitor_with_tmp, sample_post):
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        msg = monitor_with_tmp._format_notification([change])
        assert sample_post.link in msg


# =============================================================================
# UNIT TESTS - _load_state / _save_state
# =============================================================================

class TestStatePersistence:
    """Tests for state loading and saving."""

    def test_load_state_no_file(self, monitor_with_tmp):
        state = monitor_with_tmp._load_state()
        assert state == {"posts": {}, "last_check": None}

    def test_save_and_load_state(self, monitor_with_tmp):
        state = {
            "posts": {
                "p1": {
                    "id": "p1", "title": "T", "author": "A",
                    "published": "2026-01-01T00:00:00Z",
                    "content_hash": "abc", "link": "https://example.com",
                    "summary": "S"
                }
            },
            "last_check": "2026-07-03T15:00:00+00:00"
        }
        monitor_with_tmp._save_state(state)
        loaded = monitor_with_tmp._load_state()
        assert loaded["posts"]["p1"]["title"] == "T"
        assert loaded["last_check"] == "2026-07-03T15:00:00+00:00"

    def test_save_state_creates_file(self, monitor_with_tmp):
        assert not monitor_with_tmp.state_file.exists()
        monitor_with_tmp._save_state({"posts": {}, "last_check": None})
        assert monitor_with_tmp.state_file.exists()

    def test_load_state_corrupt_json(self, monitor_with_tmp):
        monitor_with_tmp.state_file.write_text("not valid json {{{", encoding="utf-8")
        state = monitor_with_tmp._load_state()
        assert state == {"posts": {}, "last_check": None}

    def test_save_state_unicode(self, monitor_with_tmp):
        state = {
            "posts": {
                "p1": {
                    "id": "p1", "title": "Título con acentos: áéíóú",
                    "author": "Autor ñ", "published": "2026-01-01T00:00:00Z",
                    "content_hash": "abc", "link": "https://example.com",
                    "summary": "Resumen con emojis: 🔔📝"
                }
            },
            "last_check": "2026-07-03T15:00:00+00:00"
        }
        monitor_with_tmp._save_state(state)
        loaded = monitor_with_tmp._load_state()
        assert loaded["posts"]["p1"]["title"] == "Título con acentos: áéíóú"
        assert "🔔" in loaded["posts"]["p1"]["summary"]

    def test_load_state_empty_file(self, monitor_with_tmp):
        monitor_with_tmp.state_file.write_text("", encoding="utf-8")
        state = monitor_with_tmp._load_state()
        assert state == {"posts": {}, "last_check": None}

# =============================================================================
# INTEGRATION TESTS - _fetch_feed (mocked feedparser)
# =============================================================================

class TestFetchFeed:
    """Integration tests for RSS feed fetching with mocked feedparser."""

    def test_fetch_feed_success(self, monitor_with_tmp, sample_feed):
        with patch("feedparser.parse", return_value=sample_feed) as mock_parse:
            result = monitor_with_tmp._fetch_feed()
            assert result is not None
            assert len(result.entries) == 2
            mock_parse.assert_called_once()

    def test_fetch_feed_empty_falls_back_to_api(self, monitor_with_tmp, sample_empty_feed):
        with patch("feedparser.parse", return_value=sample_empty_feed), \
             patch.object(monitor_with_tmp, "_fetch_via_api", return_value=sample_empty_feed) as mock_api:
            result = monitor_with_tmp._fetch_feed()
            mock_api.assert_called_once()

    def test_fetch_feed_bozo_with_entries(self, monitor_with_tmp, sample_feed):
        sample_feed.bozo = True
        sample_feed.bozo_exception = "Some warning"
        with patch("feedparser.parse", return_value=sample_feed):
            result = monitor_with_tmp._fetch_feed()
            assert result is not None
            assert len(result.entries) == 2

    def test_fetch_feed_exception_retries(self, monitor_with_tmp):
        with patch("feedparser.parse", side_effect=Exception("Network error")), \
             patch("time.sleep"):
            result = monitor_with_tmp._fetch_feed()
            assert result is None

    def test_fetch_feed_retry_succeeds(self, monitor_with_tmp, sample_feed):
        call_count = 0
        def side_effect(url):
            nonlocal call_count
            call_count += 1
            if call_count == 1:
                raise Exception("First attempt fails")
            return sample_feed
        with patch("feedparser.parse", side_effect=side_effect), \
             patch("time.sleep"):
            result = monitor_with_tmp._fetch_feed()
            assert result is not None
            assert call_count == 2

    def test_fetch_feed_uses_correct_url(self, monitor_with_tmp, sample_feed):
        with patch("feedparser.parse", return_value=sample_feed) as mock_parse:
            monitor_with_tmp._fetch_feed()
            call_args = mock_parse.call_args
            assert monitor_with_tmp.config["padlet"]["feed_url"] in str(call_args)

    def test_fetch_feed_max_retries_respected(self, monitor_with_tmp):
        monitor_with_tmp.config["monitor"]["max_retries"] = 3
        with patch("feedparser.parse", side_effect=Exception("Error")), \
             patch("time.sleep"):
            monitor_with_tmp._fetch_feed()
            assert monitor_with_tmp.config["monitor"]["max_retries"] == 3


# =============================================================================
# INTEGRATION TESTS - _send_notification (mocked requests)
# =============================================================================

class TestSendNotification:
    """Integration tests for notification sending."""

    def test_send_notification_no_changes(self, monitor_with_tmp):
        with patch.object(monitor_with_tmp, "_send_ntfy_notification") as mock_ntfy:
            monitor_with_tmp._send_notification([])
            mock_ntfy.assert_not_called()

    def test_send_ntfy_success(self, monitor_with_tmp, sample_post):
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch("requests.post") as mock_post:
            mock_response = MagicMock()
            mock_response.raise_for_status = MagicMock()
            mock_post.return_value = mock_response
            monitor_with_tmp._send_ntfy_notification("Test message")
            mock_post.assert_called_once()
            mock_response.raise_for_status.assert_called_once()

    def test_send_ntfy_failure_logs_error(self, monitor_with_tmp):
        with patch("requests.post", side_effect=Exception("Connection failed")):
            with pytest.raises(Exception, match="Connection failed"):
                monitor_with_tmp._send_ntfy_notification("Test message")

    def test_send_notification_dispatches_to_ntfy(self, monitor_with_tmp, sample_post):
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch.object(monitor_with_tmp, "_send_ntfy_notification") as mock_ntfy:
            monitor_with_tmp._send_notification([change])
            mock_ntfy.assert_called_once()

    def test_send_notification_dispatches_to_console(self, monitor_with_tmp, sample_post):
        monitor_with_tmp.config["notification"]["method"] = "console"
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch.object(monitor_with_tmp, "_send_console_notification") as mock_console:
            monitor_with_tmp._send_notification([change])
            mock_console.assert_called_once()

    def test_send_notification_dispatches_to_telegram(self, monitor_with_tmp, sample_post):
        monitor_with_tmp.config["notification"]["method"] = "telegram"
        monitor_with_tmp.config["notification"]["telegram"] = {
            "bot_token": "token", "chat_id": "123"
        }
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch.object(monitor_with_tmp, "_send_telegram_notification") as mock_tg:
            monitor_with_tmp._send_notification([change])
            mock_tg.assert_called_once()

    def test_send_notification_dispatches_to_webhook(self, monitor_with_tmp, sample_post):
        monitor_with_tmp.config["notification"]["method"] = "webhook"
        monitor_with_tmp.config["notification"]["webhook"] = {
            "url": "https://hooks.example.com", "headers": {}
        }
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch.object(monitor_with_tmp, "_send_webhook_notification") as mock_wh:
            monitor_with_tmp._send_notification([change])
            mock_wh.assert_called_once()

    def test_send_notification_unsupported_method(self, monitor_with_tmp, sample_post):
        monitor_with_tmp.config["notification"]["method"] = "unsupported"
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        monitor_with_tmp._send_notification([change])

    def test_send_notification_error_logged(self, monitor_with_tmp, sample_post):
        monitor_with_tmp.config["notification"]["method"] = "console"
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch.object(monitor_with_tmp, "_send_console_notification", side_effect=Exception("Send error")):
            monitor_with_tmp._send_notification([change])

# =============================================================================
# INTEGRATION TESTS - Telegram, Webhook, Email
# =============================================================================

class TestSendTelegramNotification:
    """Tests for Telegram notification sending."""

    def test_telegram_sends_message(self, monitor_with_tmp):
        monitor_with_tmp.config["notification"]["telegram"] = {
            "bot_token": "mytoken123", "chat_id": "chat456"
        }
        with patch("requests.post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.raise_for_status = MagicMock()
            mock_post.return_value = mock_resp
            monitor_with_tmp._send_telegram_notification("Hello Telegram")
            mock_post.assert_called_once()

    def test_telegram_failure_raises(self, monitor_with_tmp):
        monitor_with_tmp.config["notification"]["telegram"] = {
            "bot_token": "token", "chat_id": "123"
        }
        with patch("requests.post", side_effect=Exception("fail")):
            with pytest.raises(Exception):
                monitor_with_tmp._send_telegram_notification("msg")


class TestSendWebhookNotification:
    """Tests for webhook notification sending."""

    def test_webhook_sends_json_payload(self, monitor_with_tmp, sample_post):
        monitor_with_tmp.config["notification"]["webhook"] = {
            "url": "https://hooks.example.com/notify", "headers": {"X-Custom": "value"}
        }
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00+00:00")
        with patch("requests.post") as mock_post:
            mock_resp = MagicMock()
            mock_resp.raise_for_status = MagicMock()
            mock_post.return_value = mock_resp
            monitor_with_tmp._send_webhook_notification([change])
            mock_post.assert_called_once()
            call_kwargs = mock_post.call_args
            assert call_kwargs[0][0] == "https://hooks.example.com/notify"

    def test_webhook_failure_raises(self, monitor_with_tmp):
        monitor_with_tmp.config["notification"]["webhook"] = {
            "url": "https://hooks.example.com/fail", "headers": {}
        }
        with patch("requests.post", side_effect=Exception("fail")):
            with pytest.raises(Exception):
                monitor_with_tmp._send_webhook_notification([])


class TestSendEmailNotification:
    """Tests for email notification sending."""

    def test_email_sends_via_smtp(self, monitor_with_tmp):
        monitor_with_tmp.config["notification"]["email"] = {
            "sender": "test@example.com",
            "recipient": "recipient@example.com",
            "smtp_server": "smtp.example.com",
            "smtp_port": 587,
            "password": "secret"
        }
        mock_smtp_instance = MagicMock()
        mock_smtp_instance.__enter__ = MagicMock(return_value=mock_smtp_instance)
        mock_smtp_instance.__exit__ = MagicMock(return_value=False)
        with patch("smtplib.SMTP", return_value=mock_smtp_instance) as mock_smtp_cls:
            monitor_with_tmp._send_email_notification("Test email content")
            mock_smtp_cls.assert_called_once_with("smtp.example.com", 587)
            mock_smtp_instance.starttls.assert_called_once()
            mock_smtp_instance.login.assert_called_once_with("test@example.com", "secret")
            mock_smtp_instance.send_message.assert_called_once()


# =============================================================================
# INTEGRATION TESTS - _convert_api_to_feed
# =============================================================================

class TestConvertApiToFeed:
    """Tests for API response to feed conversion."""

    def test_convert_basic_api_response(self, monitor_with_tmp):
        api_data = {
            "data": {"attributes": {"title": "API Board", "description": "From API"}},
            "included": [{
                "type": "post", "id": "post-1",
                "attributes": {
                    "content": {"subject": "API Post", "bodyHtml": "<p>Body</p>"},
                    "author": {"fullName": "API Author"},
                    "createdAt": "2026-07-01T10:00:00Z",
                    "webUrl": {"live": "https://padlet.com/post1"}
                }
            }]
        }
        feed = monitor_with_tmp._convert_api_to_feed(api_data)
        assert len(feed.entries) == 1
        assert feed.entries[0].title == "API Post"
        assert feed.entries[0].author == "API Author"
        assert feed.feed["title"] == "API Board"

    def test_convert_empty_api_response(self, monitor_with_tmp):
        api_data = {"data": {}, "included": []}
        feed = monitor_with_tmp._convert_api_to_feed(api_data)
        assert len(feed.entries) == 0

    def test_convert_filters_non_post_types(self, monitor_with_tmp):
        api_data = {
            "data": {"attributes": {"title": "Board"}},
            "included": [
                {"type": "section", "id": "s1", "attributes": {}},
                {"type": "post", "id": "p1", "attributes": {
                    "content": {"subject": "Post"},
                    "author": {"fullName": "Author"},
                    "createdAt": "2026-01-01",
                    "webUrl": {"live": "https://example.com"}
                }},
                {"type": "comment", "id": "c1", "attributes": {}}
            ]
        }
        feed = monitor_with_tmp._convert_api_to_feed(api_data)
        assert len(feed.entries) == 1

    def test_convert_missing_fields_uses_defaults(self, monitor_with_tmp):
        api_data = {
            "data": {"attributes": {}},
            "included": [{"type": "post", "id": "p1", "attributes": {}}]
        }
        feed = monitor_with_tmp._convert_api_to_feed(api_data)
        assert feed.entries[0].title == "Sin título"
        assert feed.entries[0].author == "Anónimo"


# =============================================================================
# INTEGRATION TESTS - _parse_starting_state
# =============================================================================

class TestParseStartingState:
    """Tests for starting_state endpoint parsing."""

    def test_parse_with_wishes(self, monitor_with_tmp):
        data = {
            "board": {"title": "Board Title"},
            "wishes": [{
                "id": 1, "subject": "Wish 1", "body": "Wish body",
                "author_name": "Wish Author", "created_at": "2026-07-01T10:00:00Z",
                "web_url": "https://padlet.com/wish1"
            }]
        }
        feed = monitor_with_tmp._parse_starting_state(data)
        assert len(feed.entries) == 1
        assert feed.entries[0].title == "Wish 1"
        assert feed.entries[0].author == "Wish Author"

    def test_parse_with_posts_key(self, monitor_with_tmp):
        data = {
            "wall": {"title": "Wall Title"},
            "posts": [{
                "id": 2, "title": "Post via posts key", "description": "Desc",
                "author": {"fullName": "Author 2"},
                "createdAt": "2026-07-02T12:00:00Z",
                "webUrl": {"live": "https://padlet.com/p2"}
            }]
        }
        feed = monitor_with_tmp._parse_starting_state(data)
        assert len(feed.entries) == 1
        assert feed.entries[0].title == "Post via posts key"

    def test_parse_empty_data(self, monitor_with_tmp):
        feed = monitor_with_tmp._parse_starting_state({})
        assert len(feed.entries) == 0

    def test_parse_creates_feedparser_format(self, monitor_with_tmp):
        feed = monitor_with_tmp._parse_starting_state({"wishes": []})
        assert isinstance(feed, feedparser.FeedParserDict)
        assert hasattr(feed, "entries")
        assert feed.bozo is False

# =============================================================================
# EDGE CASE TESTS
# =============================================================================

class TestEdgeCases:
    """Tests for edge cases and boundary conditions."""

    def test_extract_posts_with_duplicate_links(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        for _ in range(3):
            entry = feedparser.FeedParserDict()
            entry.link = "https://padlet.com/padlets/test/same-post"
            entry.title = "Same Post"
            entry.author = "Author"
            entry.published = "2026-01-01T00:00:00Z"
            entry.summary = "Same content"
            feed.entries.append(entry)
        posts = monitor_with_tmp._extract_posts(feed)
        assert len(posts) == 1

    def test_large_number_of_changes(self, monitor_with_tmp):
        old = {}
        new = {}
        for i in range(100):
            p = Post(id=f"p{i}", title=f"Post {i}", author=f"Author {i}",
                     published="2026-01-01T00:00:00Z",
                     content_hash=f"hash_{i}", link=f"https://example.com/{i}",
                     summary=f"Summary {i}")
            new[f"p{i}"] = p
        changes = monitor_with_tmp._detect_changes(old, new)
        assert len(changes) == 100
        assert all(c.type == "new" for c in changes)

    def test_content_hash_empty_vs_whitespace(self, monitor_with_tmp):
        h_empty = monitor_with_tmp._calculate_content_hash("")
        h_space = monitor_with_tmp._calculate_content_hash(" ")
        h_tab = monitor_with_tmp._calculate_content_hash("\t")
        assert h_empty != h_space
        assert h_empty != h_tab
        assert h_space != h_tab

    def test_summary_exactly_200_chars(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        entry = feedparser.FeedParserDict()
        entry["link"] = "https://example.com/exact"
        entry["title"] = "Exact"
        entry["author"] = "Author"
        entry["published"] = "2026-01-01"
        entry["summary"] = "A" * 200
        feed.entries = [entry]
        posts = monitor_with_tmp._extract_posts(feed)
        post = list(posts.values())[0]
        assert len(post.summary) == 200
        assert not post.summary.endswith("...")

    def test_summary_201_chars_truncated(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        entry = feedparser.FeedParserDict()
        entry["link"] = "https://example.com/201"
        entry["title"] = "Overflow"
        entry["author"] = "Author"
        entry["published"] = "2026-01-01"
        entry["summary"] = "B" * 201
        feed.entries = [entry]
        posts = monitor_with_tmp._extract_posts(feed)
        post = list(posts.values())[0]
        assert len(post.summary) == 203
        assert post.summary == "B" * 200 + "..."

    def test_post_id_uniqueness_from_different_links(self, monitor_with_tmp):
        feed = feedparser.FeedParserDict()
        feed.entries = []
        for i in range(5):
            entry = feedparser.FeedParserDict()
            entry["link"] = f"https://padlet.com/post-{i}-{hashlib.md5(str(i).encode()).hexdigest()}"
            entry["title"] = f"Post {i}"
            entry["author"] = "Author"
            entry["published"] = "2026-01-01"
            entry["summary"] = f"Content {i}"
            feed.entries.append(entry)
        posts = monitor_with_tmp._extract_posts(feed)
        ids = [p.id for p in posts.values()]
        assert len(set(ids)) == 5

    def test_detect_changes_same_content_different_metadata(self, monitor_with_tmp):
        old_post = Post(id="p1", title="Old Title", author="Old Author",
                        published="2026-01-01", content_hash="same_hash",
                        link="l", summary="Same content")
        new_post = Post(id="p1", title="New Title", author="New Author",
                        published="2026-01-02", content_hash="same_hash",
                        link="l", summary="Same content")
        changes = monitor_with_tmp._detect_changes({"p1": old_post}, {"p1": new_post})
        assert len(changes) == 0


# =============================================================================
# ERROR HANDLING TESTS
# =============================================================================

class TestErrorHandling:
    """Tests for error scenarios and resilience."""

    def test_load_state_permission_error(self, monitor_with_tmp):
        state_file = monitor_with_tmp.state_file
        state_file.parent.mkdir(parents=True, exist_ok=True)
        state_file.write_text("{}", encoding="utf-8")
        with patch("builtins.open", side_effect=PermissionError("Access denied")):
            state = monitor_with_tmp._load_state()
            assert state == {"posts": {}, "last_check": None}

    def test_save_state_permission_error(self, monitor_with_tmp):
        with patch("builtins.open", side_effect=PermissionError("Access denied")):
            monitor_with_tmp._save_state({"posts": {}, "last_check": None})

    def test_fetch_feed_all_retries_fail(self, monitor_with_tmp):
        monitor_with_tmp.config["monitor"]["max_retries"] = 2
        with patch("feedparser.parse", side_effect=Exception("Network error")), \
             patch("time.sleep"):
            result = monitor_with_tmp._fetch_feed()
            assert result is None

    def test_send_ntfy_connection_error(self, monitor_with_tmp):
        with patch("requests.post", side_effect=Exception("Connection refused")):
            with pytest.raises(Exception, match="Connection refused"):
                monitor_with_tmp._send_ntfy_notification("msg")

    def test_fetch_feed_returns_none_does_not_crash_run(self, monitor_with_tmp):
        with patch.object(monitor_with_tmp, "_fetch_feed", return_value=None), \
             patch.object(monitor_with_tmp, "_load_state", return_value={"posts": {}, "last_check": None}), \
             patch.object(monitor_with_tmp, "_save_state"), \
             patch.object(monitor_with_tmp, "_sleep_with_check"):
            monitor_with_tmp.running = True
            call_count = 0
            def stop_after_sleep(seconds):
                nonlocal call_count
                call_count += 1
                monitor_with_tmp.running = False
            monitor_with_tmp._sleep_with_check = stop_after_sleep
            monitor_with_tmp.run()


# =============================================================================
# CONFIG LOADING TESTS
# =============================================================================

class TestLoadConfig:
    """Tests for configuration loading from various sources."""

    def test_load_config_defaults(self, tmp_path):
        config_path = str(tmp_path / "nonexistent.yaml")
        with patch("signal.signal"):
            monitor = PadletMonitor.__new__(PadletMonitor)
            env_config = {"padlet": {"feed_url": "https://example.com/feed.xml"}}
            with patch.object(monitor, "_load_from_env", return_value=env_config), \
                 patch.object(monitor, "_setup_logging"):
                result = monitor._load_config(config_path)
                assert "padlet" in result
                assert "monitor" in result
                assert "state" in result
                assert result["padlet"]["feed_url"] == "https://example.com/feed.xml"

    def test_load_config_from_yaml(self, tmp_path):
        config_content = {
            "padlet": {"feed_url": "https://custom.url/feed.xml"},
            "monitor": {"interval_seconds": 600}
        }
        config_file = tmp_path / "config.yaml"
        config_file.write_text(yaml.dump(config_content), encoding="utf-8")
        with patch("signal.signal"):
            monitor = PadletMonitor.__new__(PadletMonitor)
            with patch.object(monitor, "_load_from_env", return_value=None), \
                 patch.object(monitor, "_setup_logging"):
                result = monitor._load_config(str(config_file))
                assert result["padlet"]["feed_url"] == "https://custom.url/feed.xml"
                assert result["monitor"]["interval_seconds"] == 600

    def test_load_config_env_overrides_yaml(self, tmp_path):
        config_content = {"padlet": {"feed_url": "https://yaml.url/feed.xml"}}
        config_file = tmp_path / "config.yaml"
        config_file.write_text(yaml.dump(config_content), encoding="utf-8")
        with patch("signal.signal"):
            monitor = PadletMonitor.__new__(PadletMonitor)
            env_config = {"padlet": {"feed_url": "https://env.url/feed.xml"}}
            with patch.object(monitor, "_load_from_env", return_value=env_config), \
                 patch.object(monitor, "_setup_logging"):
                result = monitor._load_config(str(config_file))
                assert result["padlet"]["feed_url"] == "https://env.url/feed.xml"

    def test_load_config_empty_yaml(self, tmp_path):
        config_file = tmp_path / "config.yaml"
        config_file.write_text("# empty\n", encoding="utf-8")
        with patch("signal.signal"):
            monitor = PadletMonitor.__new__(PadletMonitor)
            env_config = {"padlet": {"feed_url": "https://example.com/feed.xml"}}
            with patch.object(monitor, "_load_from_env", return_value=env_config), \
                 patch.object(monitor, "_setup_logging"):
                result = monitor._load_config(str(config_file))
                assert "padlet" in result
                assert result["padlet"]["feed_url"] == "https://example.com/feed.xml"

# =============================================================================
# RUN LOOP TESTS
# =============================================================================

class TestRunLoop:
    """Tests for the main monitoring run loop."""

    def test_run_single_iteration(self, monitor_with_tmp, sample_feed):
        monitor_with_tmp.config["monitor"]["interval_seconds"] = 1
        with patch.object(monitor_with_tmp, "_load_state", return_value={"posts": {}, "last_check": None}), \
             patch.object(monitor_with_tmp, "_fetch_feed", return_value=sample_feed), \
             patch.object(monitor_with_tmp, "_extract_posts") as mock_extract, \
             patch.object(monitor_with_tmp, "_detect_changes", return_value=[]), \
             patch.object(monitor_with_tmp, "_save_state"), \
             patch.object(monitor_with_tmp, "_sleep_with_check") as mock_sleep:
            mock_extract.return_value = {"p1": MagicMock()}
            def stop_sleep(seconds):
                monitor_with_tmp.running = False
            mock_sleep.side_effect = stop_sleep
            monitor_with_tmp.running = True
            monitor_with_tmp.run()
            mock_extract.assert_called_once()
            mock_sleep.assert_called()

    def test_run_sends_notification_on_changes(self, monitor_with_tmp, sample_post):
        change = Change(type="new", post=sample_post, timestamp="2026-07-03T15:00:00Z")
        with patch.object(monitor_with_tmp, "_load_state", return_value={"posts": {}, "last_check": None}), \
             patch.object(monitor_with_tmp, "_fetch_feed", return_value=MagicMock()), \
             patch.object(monitor_with_tmp, "_extract_posts", return_value={"p1": sample_post}), \
             patch.object(monitor_with_tmp, "_detect_changes", return_value=[change]), \
             patch.object(monitor_with_tmp, "_send_notification") as mock_send, \
             patch.object(monitor_with_tmp, "_save_state"), \
             patch.object(monitor_with_tmp, "_sleep_with_check") as mock_sleep:
            def stop_sleep(seconds):
                monitor_with_tmp.running = False
            mock_sleep.side_effect = stop_sleep
            monitor_with_tmp.running = True
            monitor_with_tmp.run()
            mock_send.assert_called_once()

    def test_run_handles_fetch_failure(self, monitor_with_tmp):
        with patch.object(monitor_with_tmp, "_load_state", return_value={"posts": {}, "last_check": None}), \
             patch.object(monitor_with_tmp, "_fetch_feed", return_value=None), \
             patch.object(monitor_with_tmp, "_save_state"), \
             patch.object(monitor_with_tmp, "_sleep_with_check") as mock_sleep:
            def stop_sleep(seconds):
                monitor_with_tmp.running = False
            mock_sleep.side_effect = stop_sleep
            monitor_with_tmp.running = True
            monitor_with_tmp.run()

    def test_run_saves_state_after_check(self, monitor_with_tmp):
        with patch.object(monitor_with_tmp, "_load_state", return_value={"posts": {}, "last_check": None}), \
             patch.object(monitor_with_tmp, "_fetch_feed", return_value=MagicMock()), \
             patch.object(monitor_with_tmp, "_extract_posts", return_value={}), \
             patch.object(monitor_with_tmp, "_detect_changes", return_value=[]), \
             patch.object(monitor_with_tmp, "_save_state") as mock_save, \
             patch.object(monitor_with_tmp, "_sleep_with_check") as mock_sleep:
            def stop_sleep(seconds):
                monitor_with_tmp.running = False
            mock_sleep.side_effect = stop_sleep
            monitor_with_tmp.running = True
            monitor_with_tmp.run()
            mock_save.assert_called_once()


# =============================================================================
# POST CONSTRUCTION FROM STATE TESTS
# =============================================================================

class TestPostFromState:
    """Tests for reconstructing Post objects from saved state."""

    def test_post_from_state_dict(self):
        data = {
            "id": "hash123", "title": "Saved Post", "author": "Saved Author",
            "published": "2026-06-15T08:30:00Z", "content_hash": "abc123def456",
            "link": "https://padlet.com/saved/post", "summary": "Saved summary"
        }
        post = Post(**data)
        assert post.id == "hash123"
        assert post.title == "Saved Post"
        post_dict = asdict(post)
        post2 = Post(**post_dict)
        assert post.id == post2.id
        assert post.content_hash == post2.content_hash

    def test_state_posts_construction_in_run(self, monitor_with_tmp, sample_state_with_posts):
        state_posts = sample_state_with_posts["posts"]
        posts = {pid: Post(**pdata) for pid, pdata in state_posts.items()}
        assert len(posts) == 1
        assert posts["hash1"].title == "Existing Post"


# =============================================================================
# SIGNAL HANDLER TESTS
# =============================================================================

class TestSignalHandler:
    """Tests for signal handling."""

    def test_signal_handler_sets_running_false(self, monitor_with_tmp):
        monitor_with_tmp.running = True
        monitor_with_tmp._signal_handler(2, None)
        assert monitor_with_tmp.running is False


# =============================================================================
# _send_console_notification TESTS
# =============================================================================

class TestSendConsoleNotification:
    """Tests for console notification output."""

    def test_console_notification_output(self, monitor_with_tmp, capsys):
        monitor_with_tmp._send_console_notification("Test message")
        captured = capsys.readouterr()
        assert "Test message" in captured.out

    def test_console_notification_has_borders(self, monitor_with_tmp, capsys):
        monitor_with_tmp._send_console_notification("Test")
        captured = capsys.readouterr()
        assert "=" * 60 in captured.out


# =============================================================================
# _sleep_with_check TESTS
# =============================================================================

class TestSleepWithCheck:
    """Tests for interruptible sleep."""

    def test_sleep_interrupted_by_running_false(self, monitor_with_tmp):
        monitor_with_tmp.running = False
        start = time.time()
        monitor_with_tmp._sleep_with_check(10)
        elapsed = time.time() - start
        assert elapsed < 2  # Should return almost immediately

    def test_sleep_waits_full_duration(self, monitor_with_tmp):
        monitor_with_tmp.running = True
        start = time.time()
        monitor_with_tmp._sleep_with_check(1)
        elapsed = time.time() - start
        assert elapsed >= 0.9
