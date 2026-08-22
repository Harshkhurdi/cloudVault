"""Streaming storage engine.

All transfers stream through fixed-size memory buffers — files are never
loaded fully into RAM — so multi-GB videos upload/download safely.
"""

import hashlib
import mimetypes
import os
import uuid

from backend.config import DB_PATH, TMP_DIR, DEFAULT_CHUNK_SIZE
from backend.db import Database
from backend.providers import ProviderManager

_IO_BLOCK = 4 * 1024 * 1024  # 4 MB streaming buffer


def _hash_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for block in iter(lambda: f.read(_IO_BLOCK), b""):
            h.update(block)
    return h.hexdigest()


class StorageEngine:
    def __init__(self, db_path=DB_PATH):
        os.makedirs(TMP_DIR, exist_ok=True)
        self.db = Database(db_path)
        self.provider_mgr = ProviderManager()

    # ------------------------------------------------------------------ #
    # Placement & quota                                                   #
    # ------------------------------------------------------------------ #
    def select_best_account(self, chunk_size):
        """
        Auto-balancing strategy: pick the active account with the highest
        remaining free space that can still fit chunk_size.
        """
        accounts = self.db.get_accounts()
        best_account = None
        max_free_bytes = -1
        for acc in accounts:
            if acc["status"] != "active":
                continue
            free_bytes = acc["total_bytes"] - acc["used_bytes"]
            if free_bytes >= chunk_size and free_bytes > max_free_bytes:
                max_free_bytes = free_bytes
                best_account = acc
        return best_account

    def refresh_quotas(self):
        """
        Sync every account's capacity/usage with reality via `rclone about`.
        Silently skips backends without quota support.
        """
        for acc in self.db.get_accounts():
            if not acc.get("remote_name"):
                continue
            quota = self.provider_mgr.remote_quota_safe(acc["remote_name"])
            if quota:
                self.db.set_account_quota(acc["id"], quota["total"], quota["used"])

    # ------------------------------------------------------------------ #
    # Upload (streaming)                                                  #
    # ------------------------------------------------------------------ #
    def upload_file(self, filename, src_path, virtual_path="/"):
        filename = os.path.basename(filename)
        file_size = os.path.getsize(src_path)
        if file_size == 0:
            raise ValueError("Cannot upload an empty file.")

        summary = self.db.get_storage_summary()
        if summary["total_free"] < file_size:
            raise ValueError(
                f"Insufficient pool space. Required {file_size} bytes, "
                f"available {summary['total_free']} bytes."
            )

        file_id = str(uuid.uuid4())
        total_chunks = (file_size + DEFAULT_CHUNK_SIZE - 1) // DEFAULT_CHUNK_SIZE
        mime_type = mimetypes.guess_type(filename)[0] or "application/octet-stream"

        self.db.add_file(file_id, filename, virtual_path, file_size,
                         total_chunks, "", mime_type)

        full_hasher = hashlib.sha256()
        chunk_records = []

        try:
            with open(src_path, "rb") as src:
                chunk_index = 0
                while True:
                    # Cut one chunk to a local temp file while hashing.
                    chunk_tmp = os.path.join(TMP_DIR, f"{uuid.uuid4()}.part")
                    chunk_hasher = hashlib.sha256()
                    written = 0
                    try:
                        with open(chunk_tmp, "wb") as cf:
                            while written < DEFAULT_CHUNK_SIZE:
                                block = src.read(
                                    min(_IO_BLOCK, DEFAULT_CHUNK_SIZE - written))
                                if not block:
                                    break
                                cf.write(block)
                                chunk_hasher.update(block)
                                full_hasher.update(block)
                                written += len(block)

                        if written == 0:
                            break

                        account = self.select_best_account(written)
                        if not account:
                            raise RuntimeError(
                                f"Storage pool full: no connected account has "
                                f"{written} bytes free for chunk #{chunk_index}")

                        provider = self.provider_mgr.get_provider(account)
                        chunk_id = str(uuid.uuid4())
                        remote_path = provider.upload_chunk(chunk_id, chunk_tmp)

                        self.db.add_chunk(chunk_id, file_id, chunk_index,
                                          written, chunk_hasher.hexdigest(),
                                          account["id"], remote_path)
                        self.db.update_account_usage(account["id"], written)

                        chunk_records.append({
                            "chunk_index": chunk_index,
                            "chunk_id": chunk_id,
                            "size": written,
                            "account_name": account["name"],
                            "provider": account["provider"],
                            "remote": account.get("remote_name"),
                        })
                    finally:
                        if os.path.exists(chunk_tmp):
                            os.remove(chunk_tmp)

                    chunk_index += 1
                    if written < DEFAULT_CHUNK_SIZE:
                        break
        except Exception:
            # Roll back everything so the pool stays consistent.
            try:
                self.delete_file(file_id)
            except Exception:
                pass
            raise

        sha256 = full_hasher.hexdigest()
        self.db.set_file_hash(file_id, sha256)

        return {
            "file_id": file_id,
            "filename": filename,
            "file_size": file_size,
            "sha256": sha256,
            "total_chunks": len(chunk_records),
            "chunks": chunk_records,
        }

    # ------------------------------------------------------------------ #
    # Download (streaming + integrity verified)                           #
    # ------------------------------------------------------------------ #
    def download_file(self, file_id, dest_path):
        file_record = self.db.get_file(file_id)
        if not file_record:
            raise FileNotFoundError(f"File ID {file_id} not found")

        chunk_records = self.db.get_file_chunks(file_id)
        if len(chunk_records) != file_record["total_chunks"]:
            raise ValueError(
                f"Chunk metadata incomplete: expected "
                f"{file_record['total_chunks']}, found {len(chunk_records)}")

        dest_dir = os.path.dirname(os.path.abspath(dest_path)) or "."
        os.makedirs(dest_dir, exist_ok=True)
        tmp_out = dest_path + ".cvpart"
        full_hasher = hashlib.sha256()

        try:
            with open(tmp_out, "wb") as out:
                for c in chunk_records:
                    account = {"id": c["account_id"],
                               "remote_name": c["remote_name"],
                               "name": c["account_name"]}
                    provider = self.provider_mgr.get_provider(account)
                    chunk_tmp = os.path.join(TMP_DIR, f"{c['id']}.dl")
                    try:
                        provider.download_chunk(c["remote_path"], chunk_tmp)
                        if _hash_file(chunk_tmp) != c["sha256"]:
                            raise ValueError(
                                f"Integrity check failed for chunk "
                                f"#{c['chunk_index']} of file {file_id}")
                        with open(chunk_tmp, "rb") as cf:
                            for block in iter(lambda: cf.read(_IO_BLOCK), b""):
                                out.write(block)
                                full_hasher.update(block)
                    finally:
                        if os.path.exists(chunk_tmp):
                            os.remove(chunk_tmp)

            if full_hasher.hexdigest() != file_record["sha256"]:
                raise ValueError(f"Full file SHA256 mismatch for file {file_id}")

            os.replace(tmp_out, dest_path)
        finally:
            if os.path.exists(tmp_out):
                os.remove(tmp_out)

        return file_record

    # ------------------------------------------------------------------ #
    # Delete                                                              #
    # ------------------------------------------------------------------ #
    def delete_file(self, file_id):
        chunks = self.db.delete_file(file_id)
        errors = []
        for c in chunks:
            account = {"id": c["account_id"],
                       "remote_name": c["remote_name"],
                       "name": c["account_name"]}
            provider = self.provider_mgr.get_provider(account)
            try:
                provider.delete_chunk(c["remote_path"])
            except Exception as e:
                errors.append(f"chunk #{c['chunk_index']} ({c['remote_path']}): {e}")
        if errors:
            raise RuntimeError(
                "Some remote chunks could not be deleted: " + "; ".join(errors))
        return True
