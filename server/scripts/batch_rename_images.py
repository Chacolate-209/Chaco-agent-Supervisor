#!/usr/bin/env python3
import argparse
import os
import uuid
from pathlib import Path

IMAGE_EXTENSIONS = {
    ".png",
    ".jpg",
    ".jpeg",
    ".webp",
    ".bmp",
    ".gif",
    ".tif",
    ".tiff",
    ".heic",
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Batch rename all images in a folder to: <word>_01.png, <word>_02.png, ..."
        )
    )
    parser.add_argument(
        "word",
        nargs="?",
        help="Prefix word in renamed files. If omitted, the script asks interactively.",
    )
    parser.add_argument(
        "-d",
        "--dir",
        default="pic",
        help="Image folder path (default: pic)",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Show rename plan without changing files.",
    )
    return parser.parse_args()


def normalize_path(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def validate_word(word: str) -> str:
    cleaned = word.strip()
    if not cleaned:
        raise ValueError("Word cannot be empty.")
    if any(ch in cleaned for ch in ('\\', '/', ':', '*', '?', '"', '<', '>', '|')):
        raise ValueError("Word contains invalid filename characters.")
    return cleaned


def collect_images(folder: Path) -> list[Path]:
    images = [
        p
        for p in folder.iterdir()
        if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS
    ]
    images.sort(key=lambda p: p.name.lower())
    return images


def build_target_paths(images: list[Path], word: str) -> list[Path]:
    width = max(2, len(str(len(images))))
    return [
        img.with_name(f"{word}_{index:0{width}d}.png")
        for index, img in enumerate(images, start=1)
    ]


def ensure_no_external_conflicts(images: list[Path], targets: list[Path]) -> None:
    source_set = {normalize_path(p) for p in images}

    for target in targets:
        if target.exists() and normalize_path(target) not in source_set:
            raise FileExistsError(f"Target file already exists and is not in source set: {target}")


def rename_with_temp_files(images: list[Path], targets: list[Path]) -> None:
    temp_paths: list[Path] = []

    for src in images:
        temp = src.with_name(f".__rename_tmp__{uuid.uuid4().hex}{src.suffix.lower()}")
        src.rename(temp)
        temp_paths.append(temp)

    for temp, target in zip(temp_paths, targets):
        temp.rename(target)


def main() -> None:
    args = parse_args()
    word_input = args.word if args.word else input("Enter word: ")
    word = validate_word(word_input)

    folder = Path(args.dir).expanduser().resolve()
    if not folder.exists() or not folder.is_dir():
        raise FileNotFoundError(f"Folder not found: {folder}")

    images = collect_images(folder)
    if not images:
        raise FileNotFoundError(f"No images found in folder: {folder}")

    targets = build_target_paths(images, word)
    ensure_no_external_conflicts(images, targets)

    print(f"Folder: {folder}")
    print(f"Total images: {len(images)}")
    print("Rename plan:")
    for src, dst in zip(images, targets):
        print(f"  {src.name} -> {dst.name}")

    if args.dry_run:
        print("\nDry run complete. No files changed.")
        return

    rename_with_temp_files(images, targets)
    print("\nRename complete.")


if __name__ == "__main__":
    main()
