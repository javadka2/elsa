from __future__ import annotations

import shutil
import subprocess
import zipfile
from pathlib import Path

from search.common import ensure_within_home, resolve_read_path, resolve_user_path
from tools.mac.common import msg


def _destination(value: str, source: Path | None = None) -> Path:
    target = Path(value).expanduser()
    if not target.is_absolute():
        target = Path.home() / target
    target = target.resolve()
    ensure_within_home(target)
    if source is not None and target.is_dir():
        target = target / source.name
    return target


def file_action(
    action: str,
    path: str,
    destination: str = "",
    new_name: str = "",
    overwrite: bool = False,
    confirm: bool = False,
    language: str = "fa",
) -> str:
    action = action.strip().lower()
    # Read-only actions are safe anywhere macOS grants access. Mutating actions
    # remain restricted to Home exactly as before.
    if action in {"open", "reveal", "copy_path"}:
        source = resolve_read_path(path)
    else:
        source = resolve_user_path(path)
    if not source.exists():
        return msg(language, "این مسیر وجود نداره.", "That path doesn't exist.")

    if action == "open":
        subprocess.run(["/usr/bin/open", str(source)], check=True)
        return msg(language, "بازش کردم.", "Opened it.")
    if action == "reveal":
        subprocess.run(["/usr/bin/open", "-R", str(source)], check=True)
        return msg(language, "توی Finder نشونش دادم.", "I revealed it in Finder.")
    if action == "copy_path":
        subprocess.run(["/usr/bin/pbcopy"], input=str(source), text=True, check=True)
        return msg(language, "مسیرش رو کپی کردم.", "I copied its path.")

    if action == "rename":
        if not new_name.strip() or Path(new_name).name != new_name.strip():
            raise ValueError(msg(language, "اسم جدید معتبر نیست.", "The new name isn't valid."))
        target = source.with_name(new_name.strip())
    elif action in {"copy", "move", "duplicate"}:
        if action == "duplicate" and not destination:
            suffix = source.suffix
            stem = source.stem if source.is_file() else source.name
            target = source.with_name(f"{stem} copy{suffix}" if source.is_file() else f"{stem} copy")
        else:
            if not destination:
                raise ValueError(msg(language, "مقصد لازمه.", "Destination is required."))
            target = _destination(destination, source)
    elif action == "compress":
        target = _destination(destination, None) if destination else source.with_suffix(source.suffix + ".zip" if source.is_file() else ".zip")
        if target.suffix.lower() != ".zip":
            target = target.with_suffix(".zip")
    elif action == "extract":
        target = _destination(destination, None) if destination else source.with_suffix("")
    elif action == "trash":
        if not confirm:
            return msg(language, f"برای فرستادن این مورد به Trash تأیید لازم دارم: {source}", f"I need confirmation before moving this to Trash: {source}")

        # Use the user's ~/.Trash directly instead of Finder AppleScript. This
        # avoids an extra macOS Automation permission and works for normal files
        # and folders inside Home. Preserve the item if a name collision exists.
        trash_dir = Path.home() / ".Trash"
        trash_dir.mkdir(parents=True, exist_ok=True)
        target = trash_dir / source.name
        if target.exists():
            stem = source.stem if source.is_file() else source.name
            suffix = source.suffix if source.is_file() else ""
            counter = 2
            while target.exists():
                target = trash_dir / f"{stem} {counter}{suffix}"
                counter += 1
        shutil.move(str(source), str(target))
        return msg(language, "فرستادمش Trash.", "Moved it to Trash.")
    else:
        raise ValueError(msg(language, "عملیات فایل معتبر نیست.", "Unknown file action."))

    ensure_within_home(target.resolve(strict=False))
    if target.exists() and not overwrite:
        return msg(language, f"مقصد از قبل وجود داره و overwrite نکردم: {target}", f"The destination already exists, so I didn't overwrite it: {target}")

    if action in {"rename", "move"}:
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(source), str(target))
        return msg(language, f"انجام شد: {target}", f"Done: {target}")
    if action in {"copy", "duplicate"}:
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.is_dir():
            shutil.copytree(source, target, dirs_exist_ok=overwrite)
        else:
            shutil.copy2(source, target)
        return msg(language, f"کپی ساخته شد: {target}", f"Copy created: {target}")
    if action == "compress":
        target.parent.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as archive:
            if source.is_dir():
                for item in source.rglob("*"):
                    if item.is_file():
                        archive.write(item, item.relative_to(source.parent))
            else:
                archive.write(source, source.name)
        return msg(language, f"ZIP ساخته شد: {target}", f"ZIP created: {target}")
    if action == "extract":
        if source.suffix.lower() != ".zip":
            raise ValueError(msg(language, "فعلاً extract مستقیم برای ZIP فعاله.", "Direct extraction currently supports ZIP files."))
        target.mkdir(parents=True, exist_ok=True)
        with zipfile.ZipFile(source, "r") as archive:
            target_root = target.resolve()
            for member in archive.infolist():
                # Resolve existing symlinks before validating containment. A
                # string-prefix check is unsafe (e.g. "extract" vs "extract_old").
                member_path = (target_root / member.filename).resolve()
                ensure_within_home(member_path)
                try:
                    member_path.relative_to(target_root)
                except ValueError as error:
                    raise ValueError(
                        msg(language, "مسیر داخل ZIP از پوشه مقصد خارج می‌شه؛ استخراج متوقف شد.",
                            "The ZIP entry escapes the destination folder; extraction was stopped.")
                    ) from error
            archive.extractall(target_root)
        return msg(language, f"فایل‌ها استخراج شدن: {target}", f"Extracted to: {target}")
    raise AssertionError("unreachable")
