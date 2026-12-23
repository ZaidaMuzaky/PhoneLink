"""Tests for PhotoDiskCache safety, atomic commits, cleanup, and LRU eviction."""

from __future__ import annotations

import hashlib
import tempfile
from pathlib import Path

from phonelink.photos.cache import PhotoDiskCache


def _write_part(cache: PhotoDiskCache, photo_id: str, mime_type: str, data: bytes) -> Path:
    part = cache.prepare_part_path(photo_id, mime_type)
    part.write_bytes(data)
    return part


def test_safe_path_for_prevents_traversal_and_maps_mime_extensions():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "photos_cache"
        cache = PhotoDiskCache(cache_dir)

        evil_id = "../../evil"
        path = cache.safe_path_for(evil_id, "image/jpeg")
        expected_digest = hashlib.sha256(evil_id.encode("utf-8")).hexdigest()
        assert path.name == f"{expected_digest}.jpg"
        assert path.resolve().parent == cache_dir.resolve()
        assert ".." not in path.name

        assert cache.safe_path_for("p1", "image/jpeg").suffix == ".jpg"
        assert cache.safe_path_for("p1", "image/png").suffix == ".png"
        assert cache.safe_path_for("p1", "image/webp").suffix == ".webp"
        assert cache.safe_path_for("p1", "image/heic").suffix == ".heic"
        assert cache.safe_path_for("p1", "image/heif").suffix == ".heic"
        assert cache.safe_path_for("p1", "image/jpeg; charset=utf-8").suffix == ".jpg"
        assert cache.safe_path_for("p1", "application/octet-stream").suffix == ".img"

        for bad_id in ("", "   "):
            try:
                cache.safe_path_for(bad_id, "image/jpeg")
            except ValueError:
                pass
            else:
                raise AssertionError(f"Expected ValueError for blank photo_id {bad_id!r}")


def test_commit_part_atomic_and_hidden_part_files_ignored_and_cleaned():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir, max_files=2)

        part = _write_part(cache, "photo-1", "image/png", b"png-bytes")
        assert part.name.startswith(".")
        assert part.name.endswith(".part")
        assert part.exists()
        assert cache.get("photo-1") is None

        # Extra orphan .part files must not count against max_files or be returned by get().
        orphan = cache.prepare_part_path("photo-orphan", "image/jpeg")
        orphan.write_bytes(b"incomplete")
        assert cache.get("photo-orphan") is None

        dest = cache.commit_part("photo-1", "image/png", part)
        assert not part.exists()
        assert dest.exists()
        assert dest.read_bytes() == b"png-bytes"
        assert cache.get("photo-1") == dest

        # Commit photo-2; orphan .part still ignored by eviction of real items.
        part2 = _write_part(cache, "photo-2", "image/jpeg", b"jpg-bytes")
        dest2 = cache.commit_part("photo-2", "image/jpeg", part2)
        assert cache.get("photo-1") == dest
        assert cache.get("photo-2") == dest2
        assert orphan.exists()

        cache.cleanup_part_files()
        assert not orphan.exists()
        assert dest.exists()
        assert dest2.exists()


def test_commit_part_replaces_stale_extension_variant():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir)

        part_jpg = _write_part(cache, "photo-x", "image/jpeg", b"old-jpeg")
        dest_jpg = cache.commit_part("photo-x", "image/jpeg", part_jpg)
        assert dest_jpg.suffix == ".jpg"
        assert dest_jpg.exists()

        part_png = _write_part(cache, "photo-x", "image/png", b"new-png")
        dest_png = cache.commit_part("photo-x", "image/png", part_png)
        assert dest_png.suffix == ".png"
        assert dest_png.exists()
        assert not dest_jpg.exists()
        assert cache.get("photo-x") == dest_png
        assert dest_png.read_bytes() == b"new-png"


def test_commit_part_rejects_external_file():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir)
        outside = Path(tmp) / "outside.part"
        outside.write_bytes(b"sneaky")

        try:
            cache.commit_part("photo-1", "image/jpeg", outside)
        except ValueError:
            pass
        else:
            raise AssertionError("Expected ValueError when committing file outside cache_dir")

        assert outside.exists()


def test_commit_part_missing_part_preserves_prior_extension_variant():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir)

        part_jpg = _write_part(cache, "photo-keep", "image/jpeg", b"valid-jpeg")
        dest_jpg = cache.commit_part("photo-keep", "image/jpeg", part_jpg)
        assert dest_jpg.exists()

        missing_part = cache.prepare_part_path("photo-keep", "image/png")
        assert not missing_part.exists()

        try:
            cache.commit_part("photo-keep", "image/png", missing_part)
        except FileNotFoundError:
            pass
        else:
            raise AssertionError("Expected FileNotFoundError when committing missing part_path")

        assert dest_jpg.exists()
        assert dest_jpg.read_bytes() == b"valid-jpeg"
        assert cache.get("photo-keep") == dest_jpg


def test_commit_part_rejects_symlink_inside_cache_dir():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir)

        target_part = _write_part(cache, "photo-target", "image/jpeg", b"real-bytes")
        symlink_part = cache_dir / ".evil.part"
        symlink_part.symlink_to(target_part)

        try:
            cache.commit_part("photo-sym", "image/jpeg", symlink_part)
        except ValueError:
            pass
        else:
            raise AssertionError("Expected ValueError when committing symlink inside cache_dir")

        assert target_part.exists()
        assert symlink_part.is_symlink()
        assert cache.get("photo-sym") is None


def test_max_files_eviction_55_to_50():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir, max_files=50, max_bytes=10 * 1024 * 1024)

        for i in range(55):
            pid = f"photo-{i}"
            part = _write_part(cache, pid, "image/jpeg", f"data-{i}".encode("utf-8"))
            cache.commit_part(pid, "image/jpeg", part)

        remaining = [p for p in cache_dir.iterdir() if p.is_file() and not p.name.endswith(".part")]
        assert len(remaining) == 50

        for i in range(5):
            assert cache.get(f"photo-{i}") is None
        for i in range(5, 55):
            assert cache.get(f"photo-{i}") is not None


def test_max_bytes_eviction_and_oversized_single_file_kept():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir, max_files=50, max_bytes=250)

        for i in range(3):
            part = _write_part(cache, f"p{i}", "image/jpeg", b"x" * 100)
            cache.commit_part(f"p{i}", "image/jpeg", part)

        # 300 bytes > 250 bytes -> oldest (p0) evicted, p1 & p2 remain (200 bytes).
        assert cache.get("p0") is None
        assert cache.get("p1") is not None
        assert cache.get("p2") is not None

        # A single file exceeding max_bytes evicts older entries and keeps itself.
        big_part = _write_part(cache, "big", "image/jpeg", b"z" * 400)
        big_dest = cache.commit_part("big", "image/jpeg", big_part)
        assert cache.get("p1") is None
        assert cache.get("p2") is None
        assert cache.get("big") == big_dest
        assert big_dest.read_bytes() == b"z" * 400


def test_get_refreshes_lru_recency_deterministically():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache = PhotoDiskCache(cache_dir, max_files=3, max_bytes=1024 * 1024)

        for i in range(3):
            part = _write_part(cache, f"p{i}", "image/jpeg", f"v{i}".encode("utf-8"))
            cache.commit_part(f"p{i}", "image/jpeg", part)

        # Touch p0 so order becomes p1 (oldest), p2, p0 (newest).
        assert cache.get("p0") is not None

        part3 = _write_part(cache, "p3", "image/jpeg", b"v3")
        cache.commit_part("p3", "image/jpeg", part3)

        assert cache.get("p0") is not None
        assert cache.get("p1") is None
        assert cache.get("p2") is not None
        assert cache.get("p3") is not None


def test_remove_and_restart_preserves_lru_order():
    with tempfile.TemporaryDirectory() as tmp:
        cache_dir = Path(tmp) / "cache"
        cache1 = PhotoDiskCache(cache_dir, max_files=3, max_bytes=1024 * 1024)

        for i in range(3):
            part = _write_part(cache1, f"p{i}", "image/jpeg", f"v{i}".encode("utf-8"))
            cache1.commit_part(f"p{i}", "image/jpeg", part)

        # Touch p0 so on disk its mtime is newer than p1 and p2.
        assert cache1.get("p0") is not None

        # Re-open fresh instance on the same cache_dir.
        cache2 = PhotoDiskCache(cache_dir, max_files=3, max_bytes=1024 * 1024)
        part3 = _write_part(cache2, "p3", "image/jpeg", b"v3")
        cache2.commit_part("p3", "image/jpeg", part3)

        # p1 should have been evicted as oldest across restart.
        assert cache2.get("p1") is None
        assert cache2.get("p0") is not None
        assert cache2.get("p2") is not None
        assert cache2.get("p3") is not None

        cache2.remove("p0")
        assert cache2.get("p0") is None
        # Removing an absent id is a safe no-op.
        cache2.remove("does-not-exist")
        cache2.remove("")
