#!/usr/bin/env python3
import http.server
import socketserver
import json
import os
import re
import shutil
import tempfile
import urllib.parse
import uuid

from backend.engine import StorageEngine
from backend.config import PROVIDER_DEFAULT_QUOTAS, TMP_DIR
from backend.providers import ProviderManager, list_remotes, remote_quota

PORT = 8080
FRONTEND_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "frontend")
engine = StorageEngine()

class MultipartReader:
    """
    Memory-safe multipart/form-data parser.
    Streams payloads straight to disk while scanning for boundaries, so large
    uploads never sit in RAM.
    """

    def __init__(self, fp, boundary):
        self.fp = fp
        self.boundary = boundary.encode() if isinstance(boundary, str) else boundary
        self.delim = b"--" + self.boundary          # first boundary marker
        self.sep = b"\r\n--" + self.boundary        # separator before later parts
        self.buf = b""

    def _fill(self):
        chunk = self.fp.read(1024 * 1024)
        self.buf += chunk
        return bool(chunk)

    def read_until(self, token, cap=1024 * 1024):
        """Consume and return everything before token (token excluded)."""
        while True:
            i = self.buf.find(token)
            if i != -1:
                out = self.buf[:i]
                self.buf = self.buf[i + len(token):]
                return out
            if len(self.buf) > cap:
                raise ValueError(f"Multipart token too far: {token[:20]!r}")
            if not self._fill():
                raise ValueError("Unexpected EOF while parsing multipart body")

    def peek(self, n=2):
        while len(self.buf) < n:
            if not self._fill():
                raise ValueError("Unexpected EOF in multipart body")
        return self.buf[:n]

    def consume_line_break(self):
        if self.buf.startswith(b"\r\n"):
            self.buf = self.buf[2:]
        elif self.buf.startswith(b"\n"):
            self.buf = self.buf[1:]
        else:
            raise ValueError("Malformed multipart boundary line")

    def stream_payload_to(self, out_fp):
        """Stream the current part's payload to out_fp until next boundary."""
        while True:
            i = self.buf.find(self.sep)
            if i != -1:
                out_fp.write(self.buf[:i])
                self.buf = self.buf[i + len(self.sep):]
                return
            keep = max(0, len(self.buf) - (len(self.sep) - 1))
            if keep:
                out_fp.write(self.buf[:keep])
                self.buf = self.buf[keep:]
            if not self._fill():
                raise ValueError("EOF inside multipart payload")

    def at_final_boundary(self):
        return self.peek(2) == b"--"


def extract_multipart_file(body_path, content_type):
    """
    Parse a multipart/form-data body saved on disk.
    Returns (filename, staged_path) for the first file part, or (None, None).
    """
    m = re.search(r'boundary="?([^";]+)"?', content_type)
    if not m:
        raise ValueError("No boundary in Content-Type")
    reader = MultipartReader(open(body_path, "rb"), m.group(1))

    reader.read_until(reader.delim)  # skip preamble
    filename, staged = None, None
    name_re = re.compile(r'name="([^"]*)"')
    file_re = re.compile(r'filename="([^"]*)"')

    try:
        while not reader.at_final_boundary():
            reader.consume_line_break()
            headers_raw = reader.read_until(b"\r\n\r\n").decode("utf-8", "replace")
            disposition = ""
            for line in headers_raw.split("\r\n"):
                if line.lower().startswith("content-disposition:"):
                    disposition = line
                    break
            part_name_m = name_re.search(disposition)
            file_m = file_re.search(disposition)
            part_name = part_name_m.group(1) if part_name_m else ""

            if file_m and part_name == "file":
                raw_name = file_m.group(1)
                filename = os.path.basename(
                    raw_name.replace("\\", "/")) or "uploaded_file"
                fd, staged = tempfile.mkstemp(dir=TMP_DIR, suffix=".upload")
                with os.fdopen(fd, "wb") as out:
                    reader.stream_payload_to(out)
            else:
                # Non-file field: discard its payload
                reader.stream_payload_to(tempfile.TemporaryFile())
    finally:
        reader.fp.close()

    return filename, staged


class CloudVaultRequestHandler(http.server.SimpleHTTPRequestHandler):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, directory=FRONTEND_DIR, **kwargs)

    def _send_json(self, data, code=200):
        body = json.dumps(data).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _save_body_to_temp(self):
        """Stream the raw request body to a temp file on disk."""
        length = int(self.headers.get("Content-Length", 0))
        fd, path = tempfile.mkstemp(dir=TMP_DIR, suffix=".body")
        written = 0
        with os.fdopen(fd, "wb") as out:
            while written < length:
                chunk = self.rfile.read(min(1024 * 1024, length - written))
                if not chunk:
                    break
                out.write(chunk)
                written += len(chunk)
        return path

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/summary":
            summary = engine.db.get_storage_summary()
            return self._send_json(summary)

        elif path == "/api/accounts":
            engine.refresh_quotas()  # live capacity from rclone about
            accounts = engine.db.get_accounts()
            return self._send_json(accounts)

        elif path == "/api/files":
            files = engine.db.get_files()
            # attach chunk details to each file
            for f in files:
                f["chunks"] = engine.db.get_file_chunks(f["id"])
            return self._send_json(files)

        elif path == "/api/remotes":
            return self._send_json({"remotes": list_remotes()})

        elif path.startswith("/api/download/"):
            file_id = path.replace("/api/download/", "")
            try:
                out_tmp = os.path.join(TMP_DIR, f"{file_id}.serve")
                file_rec = engine.download_file(file_id, out_tmp)
            except Exception as e:
                return self._send_json({"error": str(e)}, code=400)
            try:
                self.send_response(200)
                self.send_header("Content-Type", file_rec["mime_type"])
                self.send_header("Content-Disposition", f'attachment; filename="{file_rec["filename"]}"')
                self.send_header("Content-Length", str(os.path.getsize(out_tmp)))
                self.end_headers()
                with open(out_tmp, "rb") as f:
                    shutil.copyfileobj(f, self.wfile)
            finally:
                if os.path.exists(out_tmp):
                    os.remove(out_tmp)
            return

        elif path == "/api/rclone":
            accounts = engine.db.get_accounts()
            conf = ProviderManager.generate_rclone_config(accounts)
            return self._send_json({"rclone_config": conf})

        else:
            # Fallback to static frontend files
            super().do_GET()

    def do_POST(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/accounts":
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8")
            data = json.loads(raw_body)

            name = (data.get("name") or "").strip()
            provider = data.get("provider")
            remote = (data.get("remote_name") or "").strip().rstrip(":")
            gb = data.get("gb")

            if not name or not provider:
                return self._send_json({"error": "Name and Provider are required"}, code=400)

            # Validate that the rclone remote actually exists
            available = list_remotes()
            if remote and remote not in available:
                return self._send_json(
                    {"error": f"rclone remote '{remote}' not found. "
                              f"Available: {', '.join(available) or 'none'}"}, code=400)

            # Prefer the REAL quota reported by rclone about
            quota_bytes = None
            if remote:
                q = ProviderManager.remote_quota_safe(remote)
                if q:
                    quota_bytes = q["total"]
            if quota_bytes is None:
                quota_bytes = int(float(gb) * 1024 * 1024 * 1024) if gb else \
                    PROVIDER_DEFAULT_QUOTAS.get(provider, 10 * 1024 * 1024 * 1024)

            acc_id = str(uuid.uuid4())
            engine.db.add_account(acc_id, name, provider, quota_bytes,
                                  remote_name=remote or None)
            return self._send_json({"success": True, "account_id": acc_id,
                                    "quota_bytes": quota_bytes})

        elif path == "/api/upload":
            content_type = self.headers.get("Content-Type", "")
            if "multipart/form-data" not in content_type:
                return self._send_json({"error": "Expected multipart/form-data"}, code=400)

            body_path = staged_path = None
            try:
                body_path = self._save_body_to_temp()
                filename, staged_path = extract_multipart_file(body_path, content_type)
                if not staged_path:
                    return self._send_json({"error": "No file field uploaded"}, code=400)
                res = engine.upload_file(filename, staged_path)
                return self._send_json({"success": True, "file": res})
            except Exception as e:
                return self._send_json({"error": str(e)}, code=400)
            finally:
                for p in (body_path, staged_path):
                    if p and os.path.exists(p):
                        os.remove(p)

        else:
            return self._send_json({"error": "Not Found"}, code=404)

    def do_DELETE(self):
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path.startswith("/api/files/"):
            file_id = path.replace("/api/files/", "")
            try:
                engine.delete_file(file_id)
                return self._send_json({"success": True})
            except Exception as e:
                return self._send_json({"error": str(e)}, code=400)

        elif path.startswith("/api/accounts/"):
            account_id = path.replace("/api/accounts/", "")
            try:
                engine.db.delete_account(account_id)
                return self._send_json({"success": True})
            except Exception as e:
                return self._send_json({"error": str(e)}, code=400)

        else:
            return self._send_json({"error": "Not Found"}, code=404)

def run_server():
    server_address = ('', PORT)
    httpd = socketserver.TCPServer(server_address, CloudVaultRequestHandler)
    print(f"=======================================================")
    print(f" CloudVault Web Dashboard running at http://localhost:{PORT}")
    print(f"=======================================================")
    httpd.serve_forever()

if __name__ == "__main__":
    run_server()
