"""Tests for the macOS (Martin Riedl static build) half of scripts/ffmpeg_pin.py."""

from __future__ import annotations

import hashlib
import io
import re
import stat
import sys
import zipfile
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest

if TYPE_CHECKING:
    from collections.abc import Callable
    from types import ModuleType

_REPO_ROOT = Path(__file__).resolve().parent.parent
_REAL_PIN_FILE = _REPO_ROOT / ".github" / "ffmpeg-pin.yml"
_BUILD = "1795207104_9.1"
_SHA = "a" * 64


@pytest.fixture
def mod(import_script: Callable[[str], ModuleType]) -> ModuleType:
    return import_script("ffmpeg_pin.py")


def _real_text() -> str:
    return _REAL_PIN_FILE.read_text(encoding="utf-8")


def _zip_bytes(members: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return buffer.getvalue()


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _bodies(
    mod: ModuleType,
    *,
    ffmpeg: bytes | None = None,
    ffprobe: bytes | None = None,
    license_text: bytes = b"GNU GENERAL PUBLIC LICENSE",
) -> tuple[Any, dict[str, bytes]]:
    """Return a MacPin whose hashes match the bodies, and a ``url -> body`` map."""
    ffmpeg = ffmpeg if ffmpeg is not None else _zip_bytes({"ffmpeg": b"FF"})
    ffprobe = ffprobe if ffprobe is not None else _zip_bytes({"ffprobe": b"PR"})
    pin = mod.MacPin(_BUILD, _sha(ffmpeg), _sha(ffprobe), _sha(license_text))
    urls = mod.macos_urls(pin)
    return pin, {
        urls["ffmpeg"][0]: ffmpeg,
        urls["ffprobe"][0]: ffprobe,
        urls["LICENSE.txt"][0]: license_text,
    }


def _serve(monkeypatch: pytest.MonkeyPatch, mod: ModuleType, bodies: dict[str, bytes]) -> None:
    monkeypatch.setattr(mod, "_get", lambda url: bodies[url])


# --- pin file ---------------------------------------------------------------------------------


def test_parse_macos_pin_reads_the_real_pin_file(mod: ModuleType) -> None:
    pin = mod.parse_macos_pin(_real_text())
    assert pin.build == _BUILD
    assert pin.version == "9.1"
    assert mod._TAG.match(mod.parse_pin(_real_text()).tag)


@pytest.mark.parametrize(
    "build",
    ["1795714687_N-129310-g94cafa1805", "9.1"],
    ids=["snapshot", "no-timestamp"],
)
def test_parse_macos_pin_rejects_malformed_build(mod: ModuleType, build: str) -> None:
    text = re.sub(r"(FFMPEG_MACOS_BUILD:).*", rf"\1 {build}", _real_text())
    with pytest.raises(mod.PinError, match="FFMPEG_MACOS_BUILD"):
        mod.parse_macos_pin(text)


@pytest.mark.parametrize("bad", ["a" * 63, "A" * 64], ids=["short", "uppercase"])
def test_parse_macos_pin_rejects_malformed_hash(mod: ModuleType, bad: str) -> None:
    text = re.sub(r"(FFMPEG_MACOS_FFMPEG_SHA256:).*", rf"\1 {bad}", _real_text())
    with pytest.raises(mod.PinError, match="FFMPEG_MACOS_FFMPEG_SHA256"):
        mod.parse_macos_pin(text)


def test_parse_macos_pin_rejects_missing_or_duplicate_key(mod: ModuleType) -> None:
    text = _real_text()
    without = re.sub(r"^FFMPEG_MACOS_BUILD:.*\n", "", text, flags=re.MULTILINE)
    with pytest.raises(mod.PinError, match="exactly once"):
        mod.parse_macos_pin(without)
    with pytest.raises(mod.PinError, match="exactly once"):
        mod.parse_macos_pin(text + f"FFMPEG_MACOS_BUILD: {_BUILD}\n")


def test_render_pin_leaves_macos_lines_untouched(mod: ModuleType) -> None:
    text = _real_text()
    new = mod.Pin("autobuild-2026-11-30-12-59", "ffmpeg-n9.1-1-gabcdef1234-win64-gpl-9.1.zip", _SHA)
    out = mod.render_pin(text, new)
    assert out != text

    def macos(t: str) -> list[str]:
        return [x for x in t.splitlines() if x.startswith("FFMPEG_MACOS_")]

    assert macos(out) == macos(text)
    assert len(macos(text)) == 4


def test_macos_urls(mod: ModuleType) -> None:
    urls = mod.macos_urls(mod.MacPin(_BUILD, _SHA, _SHA, _SHA))
    base = "https://ffmpeg.martin-riedl.de/download/macos/arm64/1795207104_9.1"
    assert urls["ffmpeg"][0] == f"{base}/ffmpeg.zip"
    assert urls["ffprobe"][0] == f"{base}/ffprobe.zip"
    assert urls["LICENSE.txt"][0] == (
        "https://raw.githubusercontent.com/FFmpeg/FFmpeg/n9.1/COPYING.GPLv3"
    )


# --- fetch_macos ------------------------------------------------------------------------------


def test_fetch_macos_writes_tools_and_license(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pin, bodies = _bodies(mod)
    _serve(monkeypatch, mod, bodies)
    mod.fetch_macos(pin, tmp_path / "d", tmp_path / "lic")
    assert (tmp_path / "d" / "ffmpeg").read_bytes() == b"FF"
    assert (tmp_path / "d" / "ffprobe").read_bytes() == b"PR"
    assert sorted(p.name for p in (tmp_path / "d").iterdir()) == ["ffmpeg", "ffprobe"]
    assert (tmp_path / "lic" / "LICENSE.txt").read_bytes() == b"GNU GENERAL PUBLIC LICENSE"


@pytest.mark.skipif(sys.platform == "win32", reason="POSIX mode bits")
def test_fetch_macos_marks_tools_executable(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pin, bodies = _bodies(mod)
    _serve(monkeypatch, mod, bodies)
    mod.fetch_macos(pin, tmp_path / "d", tmp_path / "lic")
    for tool in ("ffmpeg", "ffprobe"):
        assert stat.S_IMODE((tmp_path / "d" / tool).stat().st_mode) == 0o755


@pytest.mark.parametrize("which", ["ffmpeg", "ffprobe", "LICENSE.txt"])
def test_fetch_macos_any_hash_mismatch_stages_nothing(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, which: str
) -> None:
    pin, bodies = _bodies(mod)
    url = mod.macos_urls(pin)[which][0]
    bodies[url] = bodies[url] + b"tampered"
    _serve(monkeypatch, mod, bodies)
    with pytest.raises(mod.PinError, match="SHA256 mismatch"):
        mod.fetch_macos(pin, tmp_path / "d", tmp_path / "lic")
    assert not (tmp_path / "d").exists()
    assert not (tmp_path / "lic").exists()


@pytest.mark.parametrize(
    "ffmpeg_zip",
    [
        _zip_bytes({"x/ffmpeg": b"FF"}),
        _zip_bytes({"ffmpeg": b"FF", "README": b"r"}),
        _zip_bytes({}),
        _zip_bytes({"../ffmpeg": b"FF"}),
        b"not a zip",
    ],
    ids=["nested", "extra-member", "empty", "traversal", "non-zip"],
)
def test_fetch_macos_requires_exactly_one_top_level_tool(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path, ffmpeg_zip: bytes
) -> None:
    pin, bodies = _bodies(mod, ffmpeg=ffmpeg_zip)
    _serve(monkeypatch, mod, bodies)
    with pytest.raises(mod.PinError):
        mod.fetch_macos(pin, tmp_path / "d", tmp_path / "lic")
    assert not (tmp_path / "d").exists()
    assert not (tmp_path / "lic").exists()


def test_fetch_macos_command_requires_license_dest(mod: ModuleType, tmp_path: Path) -> None:
    with pytest.raises(SystemExit) as caught:
        mod.main(["fetch-macos", "--dest", str(tmp_path / "d")])
    assert caught.value.code == 2


def test_fetch_macos_command_end_to_end(
    mod: ModuleType, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    pin, bodies = _bodies(mod)
    _serve(monkeypatch, mod, bodies)
    text = _real_text()
    for key, value in (
        ("FFMPEG_MACOS_FFMPEG_SHA256", pin.ffmpeg_sha256),
        ("FFMPEG_MACOS_FFPROBE_SHA256", pin.ffprobe_sha256),
        ("FFMPEG_MACOS_LICENSE_SHA256", pin.license_sha256),
    ):
        text = re.sub(rf"^{key}:.*$", f"{key}: {value}", text, flags=re.MULTILINE)
    pin_file = tmp_path / "ffmpeg-pin.yml"
    pin_file.write_text(text, encoding="utf-8", newline="")
    argv = ["--pin-file", str(pin_file), "fetch-macos"]
    argv += ["--dest", str(tmp_path / "d"), "--license-dest", str(tmp_path / "lic")]
    assert mod.main(argv) == 0
    assert (tmp_path / "d" / "ffmpeg").is_file()
    assert (tmp_path / "lic" / "LICENSE.txt").is_file()
