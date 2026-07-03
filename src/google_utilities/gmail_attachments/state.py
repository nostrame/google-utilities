"""Local JSON state file tracking processed messages and content hashes,
so repeated runs skip work already done and never save the same photo
twice even if it was attached to more than one message."""
import json
from pathlib import Path


class DownloadState:
    def __init__(self, path: Path):
        self.path = path
        data = json.loads(path.read_text()) if path.exists() else {}
        self.processed_message_ids = set(data.get("processed_message_ids", []))
        self.content_hashes = data.get("content_hashes", {})
        # msg_id -> {"subject", "from", "date", "internal_ms", "saved_files": [...], "cleanup_action": str | None}
        self.messages = data.get("messages", {})

    def has_processed(self, msg_id: str) -> bool:
        return msg_id in self.processed_message_ids

    def has_content(self, sha256_hex: str) -> bool:
        return sha256_hex in self.content_hashes

    def mark_message_processed(self, msg_id: str) -> None:
        self.processed_message_ids.add(msg_id)

    def record_content_hash(self, sha256_hex: str, saved_path: str) -> None:
        self.content_hashes[sha256_hex] = saved_path

    def record_saved_file(
        self, msg_id: str, subject: str, sender: str, date: str, internal_ms: int, saved_path: str
    ) -> None:
        entry = self.messages.setdefault(
            msg_id,
            {
                "subject": subject,
                "from": sender,
                "date": date,
                "internal_ms": internal_ms,
                "saved_files": [],
                "cleanup_action": None,
            },
        )
        entry["saved_files"].append(saved_path)

    def pending_cleanup_messages(self):
        """Messages that have saved files and haven't had a cleanup action recorded yet."""
        return {
            msg_id: info
            for msg_id, info in self.messages.items()
            if info.get("saved_files") and info.get("cleanup_action") is None
        }

    def record_cleanup_action(self, msg_id: str, action: str) -> None:
        self.messages.setdefault(msg_id, {"saved_files": [], "cleanup_action": None})["cleanup_action"] = action

    def file_dates(self):
        """Map saved file basename -> internal_ms, for chronological grouping in the viewer."""
        result = {}
        for info in self.messages.values():
            ms = info.get("internal_ms")
            if not ms:
                continue
            for path in info.get("saved_files", []):
                result[Path(path).name] = ms
        return result

    def save(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.path.write_text(
            json.dumps(
                {
                    "processed_message_ids": sorted(self.processed_message_ids),
                    "content_hashes": self.content_hashes,
                    "messages": self.messages,
                },
                indent=2,
            )
        )
