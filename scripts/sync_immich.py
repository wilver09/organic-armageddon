#!/usr/bin/env python3
"""
sync_immich.py — Sync tagged 'Organic Armageddon' artworks from Immich into ./images/ and artworks.json
"""

import json
import os
import re
from pathlib import Path
import requests

# --- Configuration ---
IMMICH_URL = os.getenv("IMMICH_URL", "http://localhost:2283").rstrip("/")
IMMICH_API_KEY = os.getenv("IMMICH_API_KEY", "YOUR_IMMICH_API_KEY")
SERIES_TAG = "Organic Armageddon"

VALID_PHASES = [
    "Pollution",
    "Overpopulation",
    "Bacteria",
    "Abandonment",
    "Succession",
    "Restoration",
]

GALLERY_DIR = Path(__file__).resolve().parent
IMAGES_DIR = GALLERY_DIR / "images"
MANIFEST_PATH = GALLERY_DIR / "artworks.json"

HEADERS = {
    "x-api-key": IMMICH_API_KEY,
    "Accept": "application/json",
}


def humanize_filename(filename: str) -> str:
    stem = Path(filename).stem
    stem = re.sub(r"[_-]+", " ", stem)
    stem = re.sub(r"\d+$", "", stem).strip()
    return stem.title() if stem else Path(filename).stem


def get_tag_map() -> dict[str, str]:
    resp = requests.get(f"{IMMICH_URL}/api/tags", headers=HEADERS, timeout=15)
    resp.raise_for_status()
    return {t["name"].lower(): t["id"] for t in resp.json()}


def search_assets_by_tag(tag_id: str) -> list[dict]:
    payload = {"tagIds": [tag_id], "size": 500}
    resp = requests.post(
        f"{IMMICH_URL}/api/search/metadata",
        headers={**HEADERS, "Content-Type": "application/json"},
        json=payload,
        timeout=20,
    )
    resp.raise_for_status()
    return resp.json().get("assets", {}).get("items", [])


def download_asset(asset_id: str, dest_path: Path) -> None:
    resp = requests.get(
        f"{IMMICH_URL}/api/assets/{asset_id}/original",
        headers=HEADERS,
        stream=True,
        timeout=30,
    )
    resp.raise_for_status()
    with open(dest_path, "wb") as f:
        for chunk in resp.iter_content(chunk_size=65536):
            f.write(chunk)


def main():
    IMAGES_DIR.mkdir(parents=True, exist_ok=True)

    # Load existing artworks.json so manual titles/captions are preserved
    existing_entries = {}
    if MANIFEST_PATH.exists():
        with open(MANIFEST_PATH, "r", encoding="utf-8") as f:
            for item in json.load(f):
                existing_entries[item["file"]] = item

    tag_map = get_tag_map()
    series_tag_id = tag_map.get(SERIES_TAG.lower())
    if not series_tag_id:
        print(f"Tag '{SERIES_TAG}' not found in Immich.")
        return

    assets = search_assets_by_tag(series_tag_id)
    print(f"Found {len(assets)} assets tagged '{SERIES_TAG}' in Immich.")

    merged = dict(existing_entries)
    added = 0

    for asset in assets:
        asset_id = asset["id"]
        orig_name = asset.get("originalFileName", f"{asset_id}.png")
        rel_path = f"images/{orig_name}"
        dest_path = IMAGES_DIR / orig_name

        # Fetch full asset details to inspect tags & description
        detail_resp = requests.get(
            f"{IMMICH_URL}/api/assets/{asset_id}", headers=HEADERS, timeout=15
        )
        detail_resp.raise_for_status()
        detail = detail_resp.json()

        asset_tags = {t["name"].lower() for t in detail.get("tags", [])}
        matched_phase = next(
            (p for p in VALID_PHASES if p.lower() in asset_tags), None
        )

        if not matched_phase and rel_path not in merged:
            print(f"Skipping {orig_name}: missing a valid phase tag ({', '.join(VALID_PHASES)})")
            continue

        if not dest_path.exists():
            print(f"Downloading {orig_name}...")
            download_asset(asset_id, dest_path)

        if rel_path not in merged:
            description = (detail.get("exifInfo") or {}).get("description", "").strip()
            entry = {
                "file": rel_path,
                "title": description if description else humanize_filename(orig_name),
                "phase": matched_phase,
            }
            if "featured" in asset_tags:
                entry["featured"] = True
            merged[rel_path] = entry
            added += 1

    # Sort output: featured first, then by VALID_PHASES order
    phase_rank = {p: i for i, p in enumerate(VALID_PHASES)}
    sorted_artworks = sorted(
        merged.values(),
        key=lambda x: (
            0 if x.get("featured") else 1,
            phase_rank.get(x.get("phase", ""), 99),
            x.get("title", "").lower(),
        ),
    )

    with open(MANIFEST_PATH, "w", encoding="utf-8") as f:
        json.dump(sorted_artworks, f, indent=2, ensure_ascii=False)

    print(f"Sync complete. Added {added} new work(s). Total in artworks.json: {len(sorted_artworks)}")


if __name__ == "__main__":
    main()