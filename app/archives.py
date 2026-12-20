"""Archive sniffing and bounded extraction (zip / rar / 7z / uvz).

Formats are detected by magic bytes, never by file extension: ".uvz" files
are simply zip or rar archives under the hood. Encrypted archives are opened
by trying every password from a deployer-supplied word list.
"""
from __future__ import annotations

import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath, PureWindowsPath

from .config import MAX_ARCHIVE_FILES, MAX_EXTRACTED_BYTES

MAGICS: list[tuple[bytes, str]] = [
    (b"PK\x03\x04", "zip"),
    (b"PK\x05\x06", "zip"),
    (b"Rar!\x1a\x07\x00", "rar"),
    (b"Rar!\x1a\x07\x01\x00", "rar"),
    (b"7z\xbc\xaf\x27\x1c", "7z"),
    (b"\x1f\x8b", "gzip"),
]


@dataclass
class Extraction:
    source: Path
    fmt: str
    extract_dir: Path
    password: str | None
    file_count: int


class UnsafeArchive(ValueError):
    pass


class ArchiveTooLarge(ValueError):
    pass


class _EncryptedZip(Exception):
    pass


def sniff_format(path: Path) -> str | None:
    with path.open("rb") as f:
        head = f.read(8)
    for magic, name in MAGICS:
        if head.startswith(magic):
            return name
    return None


def load_passwords(path: Path | None) -> list[str]:
    """One password per line; blank lines and '#' comments are ignored."""
    if not path or not path.exists():
        return []
    out: list[str] = []
    seen: set[str] = set()
    for line in path.read_text(encoding="utf-8", errors="ignore").splitlines():
        password = line.strip()
        if password and not password.startswith("#") and password not in seen:
            out.append(password)
            seen.add(password)
    return out


def _validate_member(name: str) -> None:
    normalized = name.replace("\\", "/")
    path = PurePosixPath(normalized)
    if (not name or "\x00" in name or "\n" in name or "\r" in name
            or path.is_absolute() or PureWindowsPath(name).drive
            or any(len(part.encode("utf-8")) > 255 for part in path.parts)
            or any(part in (".", "..") for part in path.parts)):
        raise UnsafeArchive(f"unsafe archive member path: {name!r}")


def _check_limits(sizes: list[int], max_bytes: int, max_files: int) -> None:
    if len(sizes) > max_files:
        raise ArchiveTooLarge(
            f"archive contains too many files ({len(sizes)} > {max_files})"
        )
    total = sum(sizes)
    if total > max_bytes:
        raise ArchiveTooLarge(
            f"archive expands beyond the configured limit ({total} bytes)"
        )


def _list_7z(archive: Path, password: str | None) -> list[tuple[str, int]] | None:
    cmd = [
        "7z", "l", "-slt", "-ba", "-sccUTF-8", f"-p{password or ''}",
        "--", str(archive),
    ]
    try:
        proc = subprocess.run(
            cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            stdin=subprocess.DEVNULL, timeout=120,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if proc.returncode != 0:
        return None
    entries: list[tuple[str, int]] = []
    name: str | None = None
    size = 0
    is_dir = False

    def finish() -> None:
        nonlocal name, size, is_dir
        if name is not None:
            _validate_member(name)
            if not is_dir:
                entries.append((name, size))
        name, size, is_dir = None, 0, False

    for line in proc.stdout.decode("utf-8", "replace").splitlines():
        if not line.strip():
            finish()
        elif line.startswith("Path = "):
            finish()
            name = line[7:]
        elif line.startswith("Size = "):
            try:
                size = int(line[7:])
            except ValueError:
                size = 0
        elif line.startswith("Folder = "):
            is_dir = line[9:].strip() == "+"
    finish()
    return entries


def _extract_with_7z(
    archive: Path,
    dest: Path,
    passwords: list[str],
    max_bytes: int,
    max_files: int,
) -> str | None:
    """Try 7z with no password, then each password. Returns the working one."""
    for password in [None, *passwords]:
        entries = _list_7z(archive, password)
        if entries is None:
            continue
        _check_limits([size for _name, size in entries], max_bytes, max_files)
        shutil.rmtree(dest, ignore_errors=True)
        dest.mkdir(parents=True, exist_ok=True)
        cmd = [
            "7z", "x", "-y", "-snl-", f"-o{dest}", f"-p{password or ''}",
            "--", str(archive),
        ]
        try:
            proc = subprocess.run(
                cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                stdin=subprocess.DEVNULL, timeout=1800,
            )
        except subprocess.TimeoutExpired as exc:
            shutil.rmtree(dest, ignore_errors=True)
            raise ValueError("archive extraction timed out") from exc
        if proc.returncode == 0:
            if any(p.is_file() for p in dest.rglob("*")):
                return password
            shutil.rmtree(dest, ignore_errors=True)
            raise ValueError("archive contains no files")
        shutil.rmtree(dest, ignore_errors=True)
    raise ValueError(
        "archive could not be extracted; it may be corrupt or no listed password worked"
    )


def _zip_member_name(info) -> str:
    name = info.filename
    if info.flag_bits & 0x800:
        return name
    try:
        raw = name.encode("cp437")
        decoded = raw.decode("gb18030")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return name
    if any("\u2e80" <= char <= "\u9fff" for char in decoded):
        return decoded
    return name


def _extract_zip_stdlib(
    archive: Path,
    dest: Path,
    max_bytes: int,
    max_files: int,
) -> None:
    """Extract an unencrypted ZIP without trusting its member paths."""
    with zipfile.ZipFile(archive) as zf:
        infos = zf.infolist()
        if any(info.flag_bits & 0x1 for info in infos):
            raise _EncryptedZip
        files = [info for info in infos if not info.is_dir()]
        for info in infos:
            _validate_member(_zip_member_name(info))
        _check_limits([info.file_size for info in files], max_bytes, max_files)
        dest.mkdir(parents=True, exist_ok=True)
        try:
            for info in infos:
                name = _zip_member_name(info)
                relative = PurePosixPath(name.replace("\\", "/"))
                target = dest.joinpath(*relative.parts)
                if info.is_dir():
                    target.mkdir(parents=True, exist_ok=True)
                    continue
                target.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(info) as source, target.open("wb") as output:
                    shutil.copyfileobj(source, output, length=1 << 20)
        except Exception:
            shutil.rmtree(dest, ignore_errors=True)
            raise


def _file_count(root: Path) -> int:
    return sum(1 for path in root.rglob("*") if path.is_file())


def extract_any(
    archive: Path,
    dest: Path,
    passwords: list[str],
    max_bytes: int = MAX_EXTRACTED_BYTES,
    max_files: int = MAX_ARCHIVE_FILES,
) -> Extraction:
    fmt = sniff_format(archive)
    if fmt is None:
        raise ValueError(f"unrecognized archive format: {archive.name}")
    if fmt == "zip":
        try:
            _extract_zip_stdlib(archive, dest, max_bytes, max_files)
            count = _file_count(dest)
            if not count:
                raise ValueError("archive contains no files")
            return Extraction(archive, fmt, dest, None, count)
        except (_EncryptedZip, NotImplementedError):
            pass  # encryption or a compression method unsupported by zipfile
    used = _extract_with_7z(archive, dest, passwords, max_bytes, max_files)
    return Extraction(archive, fmt, dest, used, _file_count(dest))


def find_pdg_files(root: Path) -> list[Path]:
    exts = {".pdg", ".000", ".001", ".002", ".003", ".004", ".005"}
    files = [p for p in root.rglob("*") if p.is_file() and p.suffix.lower() in exts]
    files.sort(key=lambda p: str(p).lower())
    return files
