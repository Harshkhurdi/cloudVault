#!/usr/bin/env python3
import sys
import os
import uuid
import argparse
from backend.engine import StorageEngine
from backend.config import PROVIDER_DEFAULT_QUOTAS
from backend.providers import ProviderManager

def format_bytes(size):
    for unit in ['B', 'KB', 'MB', 'GB', 'TB']:
        if size < 1024.0:
            return f"{size:.2f} {unit}"
        size /= 1024.0
    return f"{size:.2f} PB"

def main():
    parser = argparse.ArgumentParser(description="CloudVault - Multi-Account Free Storage Aggregator CLI")
    subparsers = parser.add_subparsers(dest="command", help="Command to run")

    # Accounts
    subparsers.add_parser("accounts", help="List all connected cloud accounts and pool capacity")

    # Add Account
    add_acc_p = subparsers.add_parser("add-account", help="Add a new rclone remote to the pool")
    add_acc_p.add_argument("--name", required=True, help="Friendly account name (e.g. 'test1fordemo')")
    add_acc_p.add_argument("--provider", required=True, choices=list(PROVIDER_DEFAULT_QUOTAS.keys()), help="Cloud provider type")
    add_acc_p.add_argument("--remote", required=True, help="Existing rclone remote name (see: rclone listremotes)")
    add_acc_p.add_argument("--gb", type=float, default=None, help="Capacity override in GB (defaults to live rclone quota)")

    # List Files
    subparsers.add_parser("list", help="List files stored in virtual cloud pool")

    # Upload
    up_p = subparsers.add_parser("upload", help="Upload local file into virtual cloud pool")
    up_p.add_argument("filepath", help="Path to local file")

    # Download
    dl_p = subparsers.add_parser("download", help="Download file from virtual pool by ID")
    dl_p.add_argument("file_id", help="Virtual File ID")
    dl_p.add_argument("--out", help="Output file path (default: original filename)")

    # Delete
    del_p = subparsers.add_parser("delete", help="Delete file from virtual pool by ID")
    del_p.add_argument("file_id", help="Virtual File ID")

    # Export Rclone
    subparsers.add_parser("export-rclone", help="Generate rclone union configuration")

    args = parser.parse_args()
    engine = StorageEngine()

    if args.command == "accounts":
        print("Refreshing live quotas from providers (rclone about)...")
        engine.refresh_quotas()
        summary = engine.db.get_storage_summary()
        accounts = engine.db.get_accounts()

        print("\n=======================================================")
        print("          CLOUDVAULT STORAGE POOL SUMMARY              ")
        print("=======================================================")
        print(f" Total Capacity : {format_bytes(summary['total_capacity'])}")
        print(f" Total Used     : {format_bytes(summary['total_used'])}")
        print(f" Total Free     : {format_bytes(summary['total_free'])}")
        print(f" Total Accounts : {summary['account_count']}")
        print(f" Stored Files   : {summary['file_count']}")
        print("=======================================================\n")
        print(f"{'NAME':<20} | {'PROVIDER':<13} | {'REMOTE':<24} | {'USED / TOTAL':<22} | {'STATUS'}")
        print("-" * 110)
        for a in accounts:
            used_fmt = format_bytes(a['used_bytes'])
            tot_fmt = format_bytes(a['total_bytes'])
            remote = a.get('remote_name') or "-"
            print(f"{a['name']:<20} | {a['provider']:<13} | {remote:<24} | {used_fmt + ' / ' + tot_fmt:<22} | {a['status']}")
        print()

    elif args.command == "add-account":
        from backend.providers import ProviderManager, remote_quota, list_remotes

        remote = args.remote.strip().rstrip(":")
        available = list_remotes()
        if remote not in available:
            print(f"✗ rclone remote '{remote}' not found.")
            print(f"  Available remotes: {', '.join(available) if available else '(none — run: rclone config)'}")
            sys.exit(1)

        # Prefer real quota from `rclone about`
        quota_bytes = None
        q = ProviderManager.remote_quota_safe(remote)
        if q:
            quota_bytes = q["total"]
            print(f"✓ Live quota detected for '{remote}': {format_bytes(quota_bytes)}")
        if quota_bytes is None:
            quota_bytes = int(args.gb * 1024 * 1024 * 1024) if args.gb else \
                PROVIDER_DEFAULT_QUOTAS.get(args.provider, 10 * 1024 * 1024 * 1024)
            print(f"  Quota could not be auto-detected; using {'--gb override' if args.gb else 'provider default'}.")

        acc_id = str(uuid.uuid4())
        engine.db.add_account(acc_id, args.name, args.provider, quota_bytes, remote_name=remote)
        print(f"✓ Added account '{args.name}' [{args.provider}] via remote '{remote}' ({format_bytes(quota_bytes)}) to pool.")

    elif args.command == "list":
        files = engine.db.get_files()
        print("\n=======================================================")
        print("                 CLOUDVAULT VIRTUAL FILES              ")
        print("=======================================================")
        if not files:
            print("No files stored yet in your virtual pool.")
            return
        print(f"{'FILE ID':<38} | {'FILENAME':<24} | {'SIZE':<10} | {'CHUNKS'}")
        print("-" * 85)
        for f in files:
            print(f"{f['id']:<38} | {f['filename']:<24} | {format_bytes(f['file_size']):<10} | {f['total_chunks']}")
        print()

    elif args.command == "upload":
        filepath = os.path.abspath(args.filepath)
        if not os.path.exists(filepath):
            print(f"Error: File '{filepath}' not found.")
            sys.exit(1)

        filename = os.path.basename(filepath)
        print(f"Uploading '{filename}' ({format_bytes(os.path.getsize(filepath))}) into CloudVault...")

        try:
            res = engine.upload_file(filename, filepath)
            print(f"✓ Upload successful! File ID: {res['file_id']}")
            print(f"  Split into {res['total_chunks']} chunk(s) across connected cloud accounts. SHA256 verified.")
            for c in res["chunks"]:
                print(f"  └─ Chunk #{c['chunk_index']} ({format_bytes(c['size'])}) ➔ [{c['provider']}@{c.get('remote')}] {c['account_name']}")
        except Exception as e:
            print(f"✗ Upload failed: {e}")
            sys.exit(1)

    elif args.command == "download":
        try:
            # Fetch record first so we can default the output filename
            file_rec = engine.db.get_file(args.file_id)
            if not file_rec:
                raise FileNotFoundError(f"File ID {args.file_id} not found")
            out_path = args.out if args.out else file_rec["filename"]
            engine.download_file(args.file_id, out_path)
            print(f"✓ File successfully reassembled and saved to '{out_path}' ({format_bytes(os.path.getsize(out_path))}). SHA256 verified.")
        except Exception as e:
            print(f"✗ Download failed: {e}")
            sys.exit(1)

    elif args.command == "delete":
        try:
            engine.delete_file(args.file_id)
            print(f"✓ Deleted file ID '{args.file_id}' and reclaimed space across accounts.")
        except Exception as e:
            print(f"✗ Delete failed: {e}")

    elif args.command == "export-rclone":
        accounts = engine.db.get_accounts()
        conf = ProviderManager.generate_rclone_config(accounts)
        print("\n# --- Generated rclone.conf (union of your pool) ---")
        print(conf)
        print("# -----------------------------")

    else:
        parser.print_help()

if __name__ == "__main__":
    main()
