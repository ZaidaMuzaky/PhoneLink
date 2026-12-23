"""Bounded LRU disk cache for downloaded full-resolution photos (pure stdlib)."""

from __future__ import annotations

import hashlib
import os
import time
import uuid
from collections import OrderedDict
from pathlib import Path

DEFAULT_MAX_FILES = 50
DEFAULT_MAX_BYTES = 268_435_456  # 256 MiB

_MIME_TO_EXT: dict[str, str] = {
    "image/jpeg": ".jpg",
    "image/png": ".png",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heic",
}
_FALLBACK_EXT = ".img"
_KNOWN_EXTS: tuple[str, ...] = (".jpg", ".png", ".webp", ".heic", ".img")


def _validate_photo_id(photo_id: str) -> str:
    if not isinstance(photo_id, str) or not photo_id.strip():
        raise ValueError("photo_id must be a non-blank string")
    return photo_id


def _digest_for(photo_id: str) -> str:
    return hashlib.sha256(_validate_photo_id(photo_id).encode("utf-8")).hexdigest()


def _ext_for_mime(mime_type: str) -> str:
    if not isinstance(mime_type, str):
        return _FALLBACK_EXT
    mime_key = mime_type.split(";", 1)[0].strip().lower()
    return _MIME_TO_EXT.get(mime_key, _FALLBACK_EXT)


class PhotoDiskCache:
    """Content-safe, atomically committed LRU disk cache bounded by file count and total bytes.

    Each `photo_id` maps strictly to `<sha256(photo_id)><ext>` inside `cache_dir` so path
    traversal is impossible. In-progress downloads use hidden `.<digest>.<uuid>.part` files
    which are ignored by `get()` and LRU eviction.

    If a single newly committed file exceeds `max_bytes`, all older entries are evicted and
    the newly committed file itself is kept so the caller can immediately display it.
    """

    def __init__(
        self,
        cache_dir: Path,
        max_files: int = DEFAULT_MAX_FILES,
        max_bytes: int = DEFAULT_MAX_BYTES,
    ) -> None:
        self._cache_dir = Path(cache_dir)
        self._max_files = max(1, int(max_files))
        self._max_bytes = max(1, int(max_bytes))
        self._lru: OrderedDict[str, Path] = OrderedDict()
        self._last_mtime_ns: int = 0
        self._load_existing()

    @property
    def cache_dir(self) -> Path:
        """Root directory storing cached photo files."""
        return self._cache_dir

    def _ensure_inside(self, path: Path) -> Path:
        root = self._cache_dir.resolve()
        resolved = path.resolve()
        if resolved.parent != root:
            raise ValueError(f"Path {path!r} escapes cache directory {self._cache_dir!r}")
        return path

    def _is_cached_entry(self, entry: Path) -> bool:
        if entry.name.startswith(".") or entry.name.endswith(".part"):
            return False
        if entry.is_symlink() or not entry.is_file():
            return False
        try:
            self._ensure_inside(entry)
        except ValueError:
            return False
        return True

    def _load_existing(self) -> None:
        if not self._cache_dir.exists():
            return
        found: list[tuple[int, str, Path]] = []
        for entry in self._cache_dir.iterdir():
            if not self._is_cached_entry(entry):
                continue
            try:
                mtime_ns = entry.stat().st_mtime_ns
            except OSError:
                continue
            found.append((mtime_ns, entry.name, entry))
        found.sort(key=lambda item: (item[0], item[1]))
        for mtime_ns, name, path in found:
            self._lru[name] = path
            if mtime_ns > self._last_mtime_ns:
                self._last_mtime_ns = mtime_ns

    def _touch(self, path: Path) -> None:
        now_ns = max(time.time_ns(), self._last_mtime_ns + 1)
        self._last_mtime_ns = now_ns
        try:
            os.utime(path, ns=(now_ns, now_ns))
        except OSError:
            pass

    def _mark_mru(self, path: Path) -> None:
        name = path.name
        self._lru[name] = path
        self._lru.move_to_end(name)
        self._touch(path)

    def safe_path_for(self, photo_id: str, mime_type: str) -> Path:
        """Return the safe SHA-256-based destination path inside `cache_dir`."""
        digest = _digest_for(photo_id)
        ext = _ext_for_mime(mime_type)
        candidate = self._cache_dir / f"{digest}{ext}"
        return self._ensure_inside(candidate)

    def get(self, photo_id: str) -> Path | None:
        """Return the cached file path for `photo_id` if present, refreshing LRU recency."""
        if not isinstance(photo_id, str) or not photo_id.strip():
            return None
        if not self._cache_dir.exists():
            return None
        digest = _digest_for(photo_id)
        for ext in _KNOWN_EXTS:
            candidate = self._cache_dir / f"{digest}{ext}"
            if self._is_cached_entry(candidate):
                self._mark_mru(candidate)
                return candidate
            self._lru.pop(candidate.name, None)
        return None

    def prepare_part_path(self, photo_id: str, mime_type: str) -> Path:
        """Create `cache_dir` if needed and return a unique hidden `.part` staging path."""
        self.safe_path_for(photo_id, mime_type)
        digest = _digest_for(photo_id)
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        part_path = self._cache_dir / f".{digest}.{uuid.uuid4().hex}.part"
        return self._ensure_inside(part_path)

    def commit_part(self, photo_id: str, mime_type: str, part_path: Path) -> Path:
        """Atomically promote `part_path` into the cache and enforce LRU eviction bounds."""
        dest = self.safe_path_for(photo_id, mime_type)
        part = Path(part_path)
        if part.is_symlink():
            raise ValueError(f"Part path {part!r} must not be a symlink")
        if part.parent.resolve() != self._cache_dir.resolve():
            raise ValueError(f"Part path {part!r} escapes cache directory {self._cache_dir!r}")
        part = self._ensure_inside(part)
        digest = _digest_for(photo_id)

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        os.replace(part, dest)
        # Remove any stale extension variant for the same photo_id after promotion succeeds.
        for ext in _KNOWN_EXTS:
            if ext == dest.suffix:
                continue
            stale = self._cache_dir / f"{digest}{ext}"
            stale.unlink(missing_ok=True)
            self._lru.pop(stale.name, None)

        self._mark_mru(dest)
        self._evict(protected=dest.name)
        return dest

    def _evict(self, *, protected: str | None = None) -> None:
        if not self._cache_dir.exists():
            self._lru.clear()
            return

        # Reconcile tracked entries with actual non-.part files on disk.
        disk_entries: dict[str, tuple[Path, int, int]] = {}
        for entry in self._cache_dir.iterdir():
            if not self._is_cached_entry(entry):
                continue
            try:
                st = entry.stat()
            except OSError:
                continue
            disk_entries[entry.name] = (entry, st.st_size, st.st_mtime_ns)

        # Prune vanished entries.
        for name in list(self._lru):
            if name not in disk_entries:
                self._lru.pop(name, None)

        # Prepend any untracked entries sorted oldest-first by mtime.
        untracked = [
            (mtime_ns, name, path)
            for name, (path, _size, mtime_ns) in disk_entries.items()
            if name not in self._lru
        ]
        if untracked:
            untracked.sort(key=lambda item: (item[0], item[1]))
            for _mtime_ns, name, path in reversed(untracked):
                self._lru[name] = path
                self._lru.move_to_end(name, last=False)

        count = len(disk_entries)
        total_bytes = sum(size for _path, size, _mtime_ns in disk_entries.values())

        while count > self._max_files or total_bytes > self._max_bytes:
            victim_name: str | None = None
            for candidate_name in self._lru:
                if candidate_name != protected:
                    victim_name = candidate_name
                    break
            if victim_name is None:
                break
            victim_path = self._lru.pop(victim_name)
            _, victim_size, _ = disk_entries.pop(victim_name)
            victim_path.unlink(missing_ok=True)
            count -= 1
            total_bytes -= victim_size

    def remove(self, photo_id: str) -> None:
        """Remove any cached file variant for `photo_id`."""
        if not isinstance(photo_id, str) or not photo_id.strip():
            return
        if not self._cache_dir.exists():
            return
        digest = _digest_for(photo_id)
        for ext in _KNOWN_EXTS:
            candidate = self._cache_dir / f"{digest}{ext}"
            candidate.unlink(missing_ok=True)
            self._lru.pop(candidate.name, None)

    def cleanup_part_files(self) -> None:
        """Delete any leftover `.part` staging files in `cache_dir`."""
        if not self._cache_dir.exists():
            return
        for entry in self._cache_dir.iterdir():
            if entry.name.endswith(".part") and (entry.is_file() or entry.is_symlink()):
                entry.unlink(missing_ok=True)
