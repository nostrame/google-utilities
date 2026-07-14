"""Local JSON state file tracking which Takeout zip entries have been
extracted, which content hashes have been saved, and which zip files have
been fully processed -- so re-running is incremental, never saves the same
photo twice, and can refuse to redo a zip it's already finished with."""
import json
from pathlib import Path


class ExportState:
    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        self.processed_entries = set(data.get("processed_entries", []))
        self.content_hashes = data.get("content_hashes", {})
        self.processed_zip_names = set(data.get("processed_zip_names", []))

    def has_processed(self, entry_key: str) -> bool:
        return entry_key in self.processed_entries

    def has_content(self, sha256_hex: str) -> bool:
        return sha256_hex in self.content_hashes

    def has_processed_zip(self, zip_name: str) -> bool:
        return zip_name in self.processed_zip_names

    def mark_processed(self, entry_key: str) -> None:
        self.processed_entries.add(entry_key)

    def record_content_hash(self, sha256_hex: str, saved_path: str) -> None:
        self.content_hashes[sha256_hex] = saved_path

    def mark_processed_zip(self, zip_name: str) -> None:
        self.processed_zip_names.add(zip_name)

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {
                    "processed_entries": sorted(self.processed_entries),
                    "content_hashes": self.content_hashes,
                    "processed_zip_names": sorted(self.processed_zip_names),
                },
                indent=2,
            )
        )
