import sqlite3
import time
import json

class Database:
    def __init__(self, db_path):
        self.db_path = db_path
        self.init_db()

    def get_connection(self):
        conn = sqlite3.connect(self.db_path)
        conn.row_factory = sqlite3.Row
        return conn

    def init_db(self):
        with self.get_connection() as conn:
            cursor = conn.cursor()
            
            # Accounts Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS accounts (
                    id TEXT PRIMARY KEY,
                    name TEXT NOT NULL,
                    provider TEXT NOT NULL,
                    total_bytes INTEGER NOT NULL,
                    used_bytes INTEGER DEFAULT 0,
                    status TEXT DEFAULT 'active',
                    credentials_json TEXT,
                    created_at REAL
                )
            """)

            # Virtual Files Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS files (
                    id TEXT PRIMARY KEY,
                    filename TEXT NOT NULL,
                    virtual_path TEXT DEFAULT '/',
                    file_size INTEGER NOT NULL,
                    total_chunks INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    mime_type TEXT DEFAULT 'application/octet-stream',
                    created_at REAL
                )
            """)

            # File Chunks Table
            cursor.execute("""
                CREATE TABLE IF NOT EXISTS chunks (
                    id TEXT PRIMARY KEY,
                    file_id TEXT NOT NULL,
                    chunk_index INTEGER NOT NULL,
                    chunk_size INTEGER NOT NULL,
                    sha256 TEXT NOT NULL,
                    account_id TEXT NOT NULL,
                    remote_path TEXT NOT NULL,
                    FOREIGN KEY (file_id) REFERENCES files (id) ON DELETE CASCADE,
                    FOREIGN KEY (account_id) REFERENCES accounts (id) ON DELETE CASCADE
                )
            """)
            conn.commit()

        # --- Migrations (existing DBs) ---
        columns = [row[1] for row in cursor.execute("PRAGMA table_info(accounts)")]
        if "remote_name" not in columns:
            cursor.execute("ALTER TABLE accounts ADD COLUMN remote_name TEXT")
            conn.commit()

    # --- Account Operations ---
    def add_account(self, account_id, name, provider, total_bytes,
                    credentials_json="{}", remote_name=None):
        now = time.time()
        with self.get_connection() as conn:
            conn.cursor().execute("""
                INSERT INTO accounts (id, name, provider, total_bytes, used_bytes, status, credentials_json, created_at, remote_name)
                VALUES (?, ?, ?, ?, 0, 'active', ?, ?, ?)
            """, (account_id, name, provider, total_bytes, credentials_json, now, remote_name))
            conn.commit()

    def set_account_quota(self, account_id, total_bytes, used_bytes):
        with self.get_connection() as conn:
            conn.cursor().execute(
                "UPDATE accounts SET total_bytes = ?, used_bytes = ? WHERE id = ?",
                (total_bytes, used_bytes, account_id))
            conn.commit()

    def update_account_usage(self, account_id, additional_bytes):
        with self.get_connection() as conn:
            conn.cursor().execute("""
                UPDATE accounts 
                SET used_bytes = used_bytes + ? 
                WHERE id = ?
            """, (additional_bytes, account_id))
            conn.commit()

    def delete_account(self, account_id):
        with self.get_connection() as conn:
            conn.cursor().execute("DELETE FROM accounts WHERE id = ?", (account_id,))
            conn.commit()

    def get_accounts(self):
        with self.get_connection() as conn:
            rows = conn.cursor().execute("SELECT * FROM accounts ORDER BY created_at ASC").fetchall()
            return [dict(r) for r in rows]

    # --- File & Chunk Operations ---
    def add_file(self, file_id, filename, virtual_path, file_size, total_chunks, sha256, mime_type="application/octet-stream"):
        now = time.time()
        with self.get_connection() as conn:
            conn.cursor().execute("""
                INSERT INTO files (id, filename, virtual_path, file_size, total_chunks, sha256, mime_type, created_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """, (file_id, filename, virtual_path, file_size, total_chunks, sha256, mime_type, now))
            conn.commit()

    def add_chunk(self, chunk_id, file_id, chunk_index, chunk_size, sha256, account_id, remote_path):
        with self.get_connection() as conn:
            conn.cursor().execute("""
                INSERT INTO chunks (id, file_id, chunk_index, chunk_size, sha256, account_id, remote_path)
                VALUES (?, ?, ?, ?, ?, ?, ?)
            """, (chunk_id, file_id, chunk_index, chunk_size, sha256, account_id, remote_path))
            conn.commit()

    def get_files(self):
        with self.get_connection() as conn:
            rows = conn.cursor().execute("SELECT * FROM files ORDER BY created_at DESC").fetchall()
            return [dict(r) for r in rows]

    def get_file(self, file_id):
        with self.get_connection() as conn:
            row = conn.cursor().execute("SELECT * FROM files WHERE id = ?", (file_id,)).fetchone()
            return dict(row) if row else None

    def set_file_hash(self, file_id, sha256):
        with self.get_connection() as conn:
            conn.cursor().execute("UPDATE files SET sha256 = ? WHERE id = ?", (sha256, file_id))
            conn.commit()

    def get_file_chunks(self, file_id):
        with self.get_connection() as conn:
            rows = conn.cursor().execute("""
                SELECT c.*, a.name as account_name, a.provider, a.remote_name
                FROM chunks c
                JOIN accounts a ON c.account_id = a.id
                WHERE c.file_id = ?
                ORDER BY c.chunk_index ASC
            """, (file_id,)).fetchall()
            return [dict(r) for r in rows]

    def delete_file(self, file_id):
        chunks = self.get_file_chunks(file_id)
        with self.get_connection() as conn:
            # Reduce used_bytes on associated accounts
            for c in chunks:
                conn.cursor().execute("UPDATE accounts SET used_bytes = MAX(0, used_bytes - ?) WHERE id = ?", (c["chunk_size"], c["account_id"]))
            conn.cursor().execute("DELETE FROM files WHERE id = ?", (file_id,))
            conn.commit()
        return chunks

    def get_storage_summary(self):
        accounts = self.get_accounts()
        total_cap = sum(a["total_bytes"] for a in accounts)
        total_used = sum(a["used_bytes"] for a in accounts)
        total_free = max(0, total_cap - total_used)
        files_count = len(self.get_files())
        return {
            "total_capacity": total_cap,
            "total_used": total_used,
            "total_free": total_free,
            "account_count": len(accounts),
            "file_count": files_count
        }
