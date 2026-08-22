# ☁️ CloudVault — Multi-Account Cloud Storage Aggregator

CloudVault pools together the **free storage tiers of multiple cloud accounts** (Google Drive, MEGA, OneDrive, Dropbox, Box, pCloud, WebDAV…) and presents them as **one big virtual drive**. Files are transparently split into chunks, spread across your accounts with a best-fit load balancer, and reassembled — with SHA-256 integrity verification at every step — when you download them.

> **Example:** connect ~14 free Google Drive accounts (15 GB each) → get a single **200+ GB** storage pool for your photos and videos.

Powered by [rclone](https://rclone.org) under the hood, so every supported backend works with production-grade OAuth, retries, and rate-limit handling.

---

## ✨ Features

| Feature | Description |
|---|---|
| 🧩 **Chunked storage** | Files are split into 64 MB chunks and distributed across all connected accounts |
| ⚖️ **Best-fit placement** | Each chunk lands on the account with the most free space (auto-balancing) |
| 🔒 **End-to-end integrity** | Per-chunk + whole-file SHA-256 verification on every download |
| 🚰 **Streaming I/O** | Uploads/downloads stream through fixed buffers — multi-GB videos never hit RAM limits |
| 📊 **Live quota sync** | Real capacity/free space pulled from each provider via `rclone about` |
| 🔁 **Auto rollback** | Failed uploads are fully rolled back; the pool stays consistent |
| 🖥️ **Web dashboard** | Drag-and-drop uploads, chunk-map visualizer, account management, live stats |
| ⌨️ **CLI** | Scriptable upload/download/delete/account management |
| 🔗 **rclone union export** | Generate an rclone config that mounts the whole pool as one drive |

---

## 🏗️ How It Works

```
                        ┌─────────────────────────────────────┐
                        │      CloudVault (Python server)     │
                        │                                     │
  photo.jpg (5 MB) ───► │  Chunker ──► Hasher ──► Placer      │
  movie.mp4  (8 GB) ──► │  (64 MB    (SHA-256)   (best-fit    │
                        │   chunks)              by free      │
                        │                        space)       │
                        └──────┬──────────────┬───────────────┘
                               │              │
                        rclone copyto   rclone copyto
                               │              │
                 ┌─────────────▼───┐   ┌──────▼──────────────┐
                 │ gdrive_account1 │   │ mega_account2       │  ...
                 │ :cloudvault/*.chk│  │ :cloudvault/*.chk   │
                 └─────────────────┘   └─────────────────────┘

 Download = fetch chunks in order → verify each hash → reassemble → verify full hash
```

1. **Upload** — the file is read from disk in small blocks, cut into 64 MB chunks. Each chunk is hashed while being written to a temp file, uploaded to `<remote>:cloudvault/<uuid>.chk`, and recorded in SQLite.
2. **Placement** — before each chunk transfer, the engine picks the *active* account with the highest remaining free space that can fit it. Pool capacity is pre-checked, so oversized uploads fail fast.
3. **Download** — chunks are fetched in order, each verified against its stored SHA-256, appended to the output while computing the full-file hash. Any mismatch aborts with a clear integrity error.
4. **Delete** — remote chunks are removed and quota usage is reclaimed on all affected accounts.

---

## 📋 Requirements

- **Python 3.8+** (standard library only — no pip packages needed)
- **[rclone](https://rclone.org/downloads/)** installed and on your `PATH` (or `~/.local/bin/rclone`)
- At least one cloud account connected as an rclone remote

---

## 🚀 Step-by-Step Setup

### Step 1 — Install rclone

```bash
# macOS (Homebrew)
brew install rclone

# …or direct binary install (Apple Silicon):
curl -O https://downloads.rclone.org/rclone-current-osx-arm64.zip
unzip rclone-current-osx-arm64.zip
mkdir -p ~/.local/bin && cp rclone-*/rclone ~/.local/bin/
```

Verify:

```bash
rclone version
```

### Step 2 — Connect a cloud account (OAuth, no passwords!)

```bash
rclone config
# n → <remote name, e.g. gdrive_main> → drive → leave client_id/secret blank
# scope: drive → accept defaults → authorize in the browser that opens
```

Or non-interactively:

```bash
rclone config create gdrive_main drive scope=drive
```

A browser window opens → sign into the cloud account → click **Allow**. Your token is stored locally in `~/.config/rclone/rclone.conf`. CloudVault **never sees your password**.

Confirm the remote works and check its real quota:

```bash
rclone listremotes
rclone about gdrive_main:
```

### Step 3 — Add the account to your CloudVault pool

```bash
python3 cli.py add-account \
    --name "GDrive Main" \
    --provider google_drive \
    --remote gdrive_main
```

CloudVault auto-detects the real capacity via `rclone about` (you can override with `--gb 15`). Repeat Steps 2–3 for every account you want to pool.

### Step 4 — Use it!

Upload files via CLI or open the web dashboard:

```bash
python3 cli.py upload ~/Photos/vacation.jpg
python3 server.py        # → http://localhost:8080
```

---

## ⌨️ CLI Reference

```bash
python3 cli.py <command>
```

| Command | Description |
|---|---|
| `accounts` | Show pool summary + live quota refresh from all providers |
| `add-account --name X --provider google_drive --remote <rclone_remote> [--gb N]` | Add an rclone remote to the pool |
| `list` | List all files in the virtual pool |
| `upload <filepath>` | Chunk + upload a local file, print per-chunk placement |
| `download <file_id> [--out path]` | Reassemble & verify a file |
| `delete <file_id>` | Remove a file and reclaim space on all accounts |
| `export-rclone` | Print an rclone union config for mounting the whole pool |

**Example upload output:**

```
Uploading 'movie.mp4' (7.85 GB) into CloudVault...
✓ Upload successful! File ID: 9233f6b6-3169-4a81-9248-1215fe8113aa
  Split into 124 chunk(s) across connected cloud accounts. SHA256 verified.
  └─ Chunk #0 (64.00 MB) ➔ [google_drive@gdrive_main] GDrive Main
  └─ Chunk #1 (64.00 MB) ➔ [google_drive@gdrive_backup] GDrive Backup
  ...
```

## 🖥️ Web Dashboard

```bash
python3 server.py          # serves http://localhost:8080
```

- **Stats bar** — total pool capacity, free space, usage progress
- **Drag & drop zone** — upload any file; it's chunked and streamed automatically
- **Account cards** — live used/free per connected remote, delete accounts
- **Chunk map modal** — click a file to see exactly which account holds each chunk
- **Export rclone.conf** — copies a union config so you can mount your entire pool as one drive:

```bash
rclone mount cloudvault_union: ~/CloudVaultDrive --vfs-cache-mode writes
```

## 📈 Scaling to 200 GB+

Every provider free tier counts toward one pool:

| Provider | Free tier | Accounts needed for 200 GB |
|---|---|---|
| Google Drive | 15 GB | ~14 |
| MEGA | 20 GB | 10 |
| Mix (GDrive + MEGA + Box + pCloud…) | 5–20 GB | ~12–15 |

Tips:

- Google heavily rate-limits rclone's **shared client ID** — create your [own client ID](https://rclone.org/drive/#making-your-own-client-id) for much faster uploads
- Chunks are 64 MB by default — tune `DEFAULT_CHUNK_SIZE` in `backend/config.py` if you store many tiny files vs. huge videos

## 🔐 Security Notes

- **No passwords, ever.** All provider auth is handled by rclone's OAuth flow; tokens stay in *your* local `~/.config/rclone/rclone.conf`
- Your SQLite DB (`cloud_vault.db`) maps virtual files → chunks → accounts but contains no credentials
- Every chunk is checksummed at upload *and* download — silent corruption or provider-side tampering is detected immediately
- Consider enabling rclone crypt remotes if you need server-side encryption

## 🆘 Troubleshooting

| Problem | Fix |
|---|---|
| `rclone binary not found` | Install rclone or ensure it's on PATH (`which rclone`) |
| `rclone remote 'X' not found` | Run `rclone listremotes`; add it with `rclone config` |
| `Insufficient pool space` | Pool is full — add another account or delete files |
| OAuth "unverified app" warning | Normal for rclone's shared client → *Advanced → Continue* |
| Token expired errors | `rclone config reconnect <remote>` re-authorizes |

## 📁 Project Structure

```
cloudvault/
├── server.py           # HTTP server + REST API + streaming multipart parser
├── cli.py              # Command-line interface
├── backend/
│   ├── engine.py       # Streaming chunked storage engine (upload/download/delete)
│   ├── providers.py    # rclone adapter + quota queries + union config generator
│   ├── chunker.py      # Chunk splitting / hashing helpers
│   ├── db.py           # SQLite metadata (accounts, files, chunk map)
│   └── config.py       # Paths, chunk size, provider defaults
├── frontend/           # Vanilla JS single-page dashboard
│   ├── index.html
│   ├── app.js
│   └── style.css
├── vault_data/         # Runtime temp staging (gitignored)
└── cloud_vault.db      # Local metadata DB (gitignored)
```

## 📄 License

MIT — use it, fork it, pool all the free tiers you like.
