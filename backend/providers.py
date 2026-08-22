"""Real storage providers backed by rclone (https://rclone.org).

Every CloudVault account maps to an rclone remote (e.g. `gdrive_test1fordemo`)
that the user has authenticated via `rclone config`. Chunks are uploaded to
`<remote>:cloudvault/<chunk_id>.chk` using rclone's native transfer engine,
which handles OAuth refresh, retries, rate-limit backoff and checksumming for
all supported backends (Google Drive, MEGA, OneDrive, Dropbox, S3, WebDAV...).
"""

import json
import subprocess

from backend.config import RCLONE_BIN, VAULT_FOLDER


class RcloneError(RuntimeError):
    """Raised when an rclone command fails."""


def _run(args, timeout=1800):
    cmd = [RCLONE_BIN] + args
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    except FileNotFoundError:
        raise RcloneError(
            f"rclone binary not found at '{RCLONE_BIN}'. Install rclone first."
        )
    except subprocess.TimeoutExpired:
        raise RcloneError(f"rclone timed out after {timeout}s: {' '.join(args)}")
    if proc.returncode != 0:
        raise RcloneError(
            (proc.stderr or proc.stdout or "unknown rclone error").strip()
        )
    return proc.stdout


def list_remotes():
    """Return the names of all rclone remotes configured on this machine."""
    out = _run(["listremotes"])
    return [line.strip().rstrip(":") for line in out.splitlines() if line.strip()]


def remote_quota(remote):
    """
    Query real capacity via `rclone about`.
    Returns {'total','used','free'} in bytes, or None if the backend does not
    support quota reporting.
    """
    try:
        out = _run(["about", f"{remote}:", "--json"], timeout=120)
        data = json.loads(out)
    except (RcloneError, ValueError):
        return None
    total = data.get("total")
    if not total:
        return None
    used = int(data.get("used") or 0)
    free = int(data.get("free") or max(0, total - used))
    return {"total": int(total), "used": used, "free": free}


class RcloneProvider:
    """Adapter that stores/retrieves chunks on one rclone remote."""

    def __init__(self, account):
        self.account = account
        self.remote = account["remote_name"]
        if not self.remote:
            raise ValueError(
                f"Account '{account['name']}' has no rclone remote assigned."
            )
        self.base = f"{self.remote}:{VAULT_FOLDER}"

    def upload_chunk(self, chunk_id, src_path):
        dest = f"{self.base}/{chunk_id}.chk"
        _run(["copyto", src_path, dest])
        return dest

    def download_chunk(self, remote_path, dest_path):
        _run(["copyto", remote_path, dest_path])
        return dest_path

    def delete_chunk(self, remote_path):
        _run(["deletefile", remote_path])


class ProviderManager:
    """Hands out one provider adapter per CloudVault account."""

    def __init__(self, base_vault_dir=None):  # kept for backward-compat signature
        pass

    def get_provider(self, account):
        return RcloneProvider(account)

    @staticmethod
    def remote_quota_safe(remote):
        """Quota lookup that returns None on any failure (never raises)."""
        try:
            return remote_quota(remote)
        except Exception:
            return None

    @staticmethod
    def generate_rclone_config(accounts):
        """
        Generate an rclone union config combining every account's remote,
        exposing the entire pooled storage as a single mountable drive.
        """
        upstreams = [
            f"{acc['remote_name']}:{VAULT_FOLDER}"
            for acc in accounts
            if acc.get("remote_name")
        ]
        lines = ["[cloudvault_union]", "type = union"]
        if upstreams:
            lines.append(f"upstreams = {' '.join(upstreams)}")
        else:
            lines.append("# no remotes added yet")
        lines += ["action_policy = eplfu", "create_policy = eplfu", ""]
        return "\n".join(lines)
