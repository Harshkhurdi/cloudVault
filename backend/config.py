import os
import shutil

BASE_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA_DIR = os.path.join(BASE_DIR, "vault_data")
TMP_DIR = os.path.join(DATA_DIR, "tmp")  # staging area for chunk transfers
DB_PATH = os.path.join(BASE_DIR, "cloud_vault.db")

# Default chunk size: 64 MB. Keeps API-call overhead low for large photo/video
# libraries (a 200 GB pool ~= 3,200 chunks instead of 20,000 at 10 MB).
DEFAULT_CHUNK_SIZE = 64 * 1024 * 1024

# Folder created inside every rclone remote to hold CloudVault chunks,
# keeping the provider accounts tidy.
VAULT_FOLDER = "cloudvault"

# rclone binary location (setup installs it to ~/.local/bin; fall back to PATH)
RCLONE_BIN = os.path.expanduser("~/.local/bin/rclone")
if not os.path.exists(RCLONE_BIN):
    RCLONE_BIN = shutil.which("rclone") or "rclone"

# Known Provider Free Limits (in Bytes).
# Used ONLY as a fallback when a remote cannot report its own quota
# (i.e. `rclone about` unsupported for that backend).
PROVIDER_DEFAULT_QUOTAS = {
    "google_drive": 15 * 1024 * 1024 * 1024,   # 15 GB
    "mega": 20 * 1024 * 1024 * 1024,           # 20 GB
    "box": 10 * 1024 * 1024 * 1024,            # 10 GB
    "pcloud": 10 * 1024 * 1024 * 1024,         # 10 GB
    "onedrive": 5 * 1024 * 1024 * 1024,        # 5 GB
    "proton_drive": 5 * 1024 * 1024 * 1024,    # 5 GB
    "dropbox": 2 * 1024 * 1024 * 1024,         # 2 GB
    "custom_webdav": 10 * 1024 * 1024 * 1024   # 10 GB
}
