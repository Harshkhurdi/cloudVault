import hashlib
import os

class Chunker:
    def __init__(self, chunk_size=10 * 1024 * 1024):
        self.chunk_size = chunk_size

    @staticmethod
    def calculate_sha256(file_path):
        sha256_hash = hashlib.sha256()
        with open(file_path, "rb") as f:
            for byte_block in iter(lambda: f.read(4096 * 1024), b""):
                sha256_hash.update(byte_block)
        return sha256_hash.hexdigest()

    @staticmethod
    def calculate_bytes_sha256(data_bytes):
        return hashlib.sha256(data_bytes).hexdigest()

    def split_file(self, file_path):
        """
        Yields tuple: (chunk_index, chunk_data, chunk_hash, chunk_size)
        """
        file_size = os.path.getsize(file_path)
        chunk_index = 0
        with open(file_path, "rb") as f:
            while True:
                chunk_data = f.read(self.chunk_size)
                if not chunk_data:
                    break
                chunk_hash = hashlib.sha256(chunk_data).hexdigest()
                yield chunk_index, chunk_data, chunk_hash, len(chunk_data)
                chunk_index += 1

    def split_bytes(self, data_bytes):
        """
        Yields tuple: (chunk_index, chunk_data, chunk_hash, chunk_size)
        """
        total_len = len(data_bytes)
        offset = 0
        chunk_index = 0
        while offset < total_len:
            chunk_data = data_bytes[offset:offset + self.chunk_size]
            chunk_hash = hashlib.sha256(chunk_data).hexdigest()
            yield chunk_index, chunk_data, chunk_hash, len(chunk_data)
            offset += self.chunk_size
            chunk_index += 1

    @staticmethod
    def reassemble_file(chunk_bytes_list, output_path):
        """
        Takes an ordered list of chunk bytes and writes to output_path.
        """
        with open(output_path, "wb") as f:
            for chunk_data in chunk_bytes_list:
                f.write(chunk_data)
        return Chunker.calculate_sha256(output_path)
