#!/usr/bin/env python3
"""Download the whole D3d12infoDB database into a single JSON file.

Usage:
    python download_db.py [--dir DIR]

Result: DIR/reports.json - JSON array with every report in the database.
Default DIR is the per-user cache directory (see default_data_dir below).
Rerunning is cheap: only changed parts of the database are downloaded again.

Algorithm:
  1. GET https://d3d12infodbstorage.boolka.dev/chunks.json
     -> JSON array of {"First": int, "Last": int, "Revision": str}
  2. For every entry GET
     https://d3d12infodbstorage.boolka.dev/chunks/{First}-{Last}.{Revision}.json
     -> JSON array of reports. A URL with a given Revision never changes, so it can be cached forever.
  3. Concatenate all chunk arrays (in chunks.json order) into one array. That is the whole database.

Only uses the Python standard library. Only accesses https://d3d12infodbstorage.boolka.dev
"""

import argparse
import gzip
import json
import os
import re
import sys
import urllib.request

STORAGE_ADDRESS = "https://d3d12infodbstorage.boolka.dev"
USER_AGENT = "d3d12infodb-skill/1.0"
TIMEOUT_SECONDS = 120

# {First}-{Last}.{Revision}.json, Revision is a hex hash
CHUNK_NAME_REGEX = re.compile(r"[0-9]+-[0-9]+\.[0-9a-f]+\.json")


def default_data_dir():
    """Per-user cache directory. Keep in sync with default_data_dir in query_db.py"""
    if sys.platform == "win32":
        base = os.environ.get("LOCALAPPDATA") or os.path.join(os.path.expanduser("~"), "AppData", "Local")
    elif sys.platform == "darwin":
        base = os.path.join(os.path.expanduser("~"), "Library", "Caches")
    else:
        base = os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache")
    return os.path.join(base, "d3d12infodb")


def fetch(url):
    request = urllib.request.Request(url, headers={"Accept-Encoding": "gzip", "User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as response:
        data = response.read()
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            data = gzip.decompress(data)
    return data


def write_atomic(path, data):
    temp_path = path + ".tmp"
    with open(temp_path, "wb") as f:
        f.write(data)
    os.replace(temp_path, path)


def main():
    parser = argparse.ArgumentParser(description="Download the D3d12infoDB database to DIR/reports.json")
    parser.add_argument("--dir", default=default_data_dir(), help="Data directory (default: %(default)s)")
    args = parser.parse_args()

    data_dir = os.path.abspath(args.dir)
    chunk_dir = os.path.join(data_dir, "chunks")
    os.makedirs(chunk_dir, exist_ok=True)

    manifest_bytes = fetch(STORAGE_ADDRESS + "/chunks.json")
    manifest = json.loads(manifest_bytes)

    downloaded = 0
    reused = 0
    wanted_files = set()
    reports = []
    for chunk in manifest:
        file_name = "{}-{}.{}.json".format(int(chunk["First"]), int(chunk["Last"]), chunk["Revision"])
        # Guard against anything that could escape the chunk directory
        if not CHUNK_NAME_REGEX.fullmatch(file_name):
            raise ValueError("Unexpected chunk name: " + file_name)
        wanted_files.add(file_name)
        chunk_path = os.path.join(chunk_dir, file_name)

        chunk_data = None
        if os.path.exists(chunk_path):
            try:
                with open(chunk_path, "rb") as f:
                    chunk_data = json.loads(f.read())
                reused += 1
            except ValueError:
                chunk_data = None  # Corrupted cache file, download again
        if chunk_data is None:
            chunk_bytes = fetch(STORAGE_ADDRESS + "/chunks/" + file_name)
            chunk_data = json.loads(chunk_bytes)
            write_atomic(chunk_path, chunk_bytes)
            downloaded += 1
        reports.extend(chunk_data)

    # Remove chunks that are no longer part of the database, and temporary files of interrupted downloads.
    # DIR is chosen by the user and may contain unrelated files, so only touch files named like chunks
    for file_name in os.listdir(chunk_dir):
        path = os.path.join(chunk_dir, file_name)
        chunk_name = file_name[:-len(".tmp")] if file_name.endswith(".tmp") else file_name
        if file_name not in wanted_files and CHUNK_NAME_REGEX.fullmatch(chunk_name) and os.path.isfile(path):
            os.remove(path)

    reports_path = os.path.join(data_dir, "reports.json")
    write_atomic(reports_path, json.dumps(reports, separators=(",", ":")).encode("utf-8"))
    write_atomic(os.path.join(data_dir, "chunks.json"), manifest_bytes)

    latest_id = max((r.get("ID", 0) for r in reports), default=0)
    print("Database saved to: " + reports_path)
    print("Reports: {}, latest report ID: {}".format(len(reports), latest_id))
    print("Chunks: {} downloaded, {} reused from cache".format(downloaded, reused))


if __name__ == "__main__":
    main()
