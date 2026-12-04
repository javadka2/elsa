from pathlib import Path
import subprocess


LOCATIONS = {
    "desktop": Path.home() / "Desktop",
    "documents": Path.home() / "Documents",
    "downloads": Path.home() / "Downloads",
    "home": Path.home(),
}


def _is_en(language: str) -> bool:
    return language == "en"


def get_location(location: str) -> Path:
    location = location.lower().strip()

    if location not in LOCATIONS:
        raise ValueError(
            f"Location '{location}' is not allowed."
        )

    return LOCATIONS[location]


def validate_name(
    name: str,
    language: str = "fa",
) -> str:
    name = name.strip()

    if not name:
        raise ValueError(
            "File or folder name can't be empty."
            if _is_en(language)
            else "نام فایل یا پوشه نمی‌تونه خالی باشه."
        )

    path = Path(name)

    if (
        path.is_absolute()
        or len(path.parts) != 1
        or name in {".", ".."}
    ):
        raise ValueError(
            "That file or folder name isn't valid."
            if _is_en(language)
            else "نام فایل یا پوشه معتبر نیست."
        )

    return name


def create_folder(
    name: str,
    location: str = "desktop",
    language: str = "fa",
) -> str:
    name = validate_name(name, language)
    base_path = get_location(location)
    folder_path = base_path / name

    folder_path.mkdir(
        parents=True,
        exist_ok=True,
    )

    if _is_en(language):
        return f"Yep, folder created: {folder_path}"

    return f"آره، پوشه ساخته شد: {folder_path}"


def create_file(
    name: str,
    location: str = "desktop",
    language: str = "fa",
) -> str:
    name = validate_name(name, language)
    base_path = get_location(location)
    file_path = base_path / name

    file_path.touch(exist_ok=True)

    if _is_en(language):
        return f"Yep, file created: {file_path}"

    return f"آره، فایل ساخته شد: {file_path}"


def write_file(
    name: str,
    content: str,
    location: str = "desktop",
    overwrite: bool = False,
    language: str = "fa",
) -> str:
    name = validate_name(name, language)
    base_path = get_location(location)
    file_path = base_path / name

    if (
        file_path.exists()
        and file_path.stat().st_size > 0
        and not overwrite
    ):
        if _is_en(language):
            return (
                "That file already has content, so I didn't overwrite it. "
                "Tell me explicitly if you want me to replace the old content."
            )

        return (
            "این فایل از قبل محتوا داره و برای امنیت روش ننوشتم. "
            "اگه می‌خوای جایگزینش کنم، صریحاً بگو محتوای قبلی overwrite بشه."
        )

    file_path.write_text(
        content,
        encoding="utf-8",
    )

    # A successful write call is not enough to claim success. Read the file
    # back and compare exact UTF-8 text before reporting that it was saved.
    if not file_path.is_file():
        raise OSError(f"Write verification failed: file was not created: {file_path}")
    saved_content = file_path.read_text(encoding="utf-8")
    if saved_content != content:
        raise OSError(f"Write verification failed: saved content differs: {file_path}")

    if _is_en(language):
        return f"Verified: content was saved and read back successfully at: {file_path}"

    return f"تأیید شد، محتوا ذخیره شد و دوباره از فایل خوانده شد: {file_path}"


def open_app(
    app_name: str,
    language: str = "fa",
) -> str:
    app_name = app_name.strip()

    if not app_name:
        raise ValueError(
            "App name can't be empty."
            if _is_en(language)
            else "نام برنامه نمی‌تونه خالی باشه."
        )

    subprocess.run(
        ["open", "-a", app_name],
        check=True,
    )

    if _is_en(language):
        return f"Yep, I opened {app_name}."

    return f"آره، {app_name} رو باز کردم."
