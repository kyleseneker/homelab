"""Exercise embedded app scripts without a cluster or application credentials."""
import http.server
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import tempfile
import threading
import time
import unittest
import zipfile

import yaml

REPO = Path(__file__).resolve().parents[1]
APPS = REPO / "k8s/clusters/homelabk8s01/apps"


def configmap_data(path):
    for document in yaml.safe_load_all(path.read_text()):
        if document and document.get("kind") == "ConfigMap":
            return document["data"]
    raise AssertionError(f"No ConfigMap found in {path}")


class RecyclarrRuntimeTests(unittest.TestCase):
    def test_process_identity_matches_nfs_media_identity(self):
        media = configmap_data(APPS / "media/prereqs/env.yml")
        values = yaml.safe_load((APPS / "media/recyclarr/values.yml").read_text())
        security = values["podSecurityContext"]
        self.assertEqual(security["runAsUser"], int(media["PUID"]))
        self.assertEqual(security["runAsGroup"], int(media["PGID"]))
        self.assertEqual(security["fsGroup"], int(media["PGID"]))


class BackupRuntimeTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.source = self.root / "source"
        self.target = self.root / "backup"
        self.source.mkdir()
        self.target.mkdir()
        self.scripts = configmap_data(APPS / "media/config-backup/script.yml")

    def run_script(self, script, **environment):
        script = script.replace('Path("/data")', f"Path({str(self.source)!r})")
        script = script.replace('Path("/backup")', f"Path({str(self.target)!r})")
        return subprocess.run(
            [os.sys.executable, "-c", script],
            env={**os.environ, **environment}, capture_output=True, text=True,
        )

    def test_both_sqlite_dumps_capture_committed_live_wal(self):
        writer = sqlite3.connect(self.source / "test.db")
        self.addCleanup(writer.close)
        writer.execute("pragma journal_mode=wal")
        writer.execute("create table records (value text)")
        writer.execute("insert into records values ('committed')")
        writer.commit()
        # Keep the writer open: the committed data is still in its WAL.
        cases = [
            (self.scripts["dump.py"], self.target / "fixture/test.db"),
            (configmap_data(APPS / "uptime-kuma/backup.yml")["dump.py"], self.target / "test.db"),
        ]
        for script, destination in cases:
            with self.subTest(destination=destination):
                result = self.run_script(script, APP_NAME="fixture")
                self.assertEqual(result.returncode, 0, result.stderr)
                with sqlite3.connect(destination) as restored:
                    self.assertEqual(restored.execute("pragma integrity_check").fetchone(), ("ok",))
                    self.assertEqual(restored.execute("select value from records").fetchone(), ("committed",))

    def test_stale_or_corrupt_native_archive_cannot_replace_last_good_copy(self):
        archive = self.source / "native.zip"
        with zipfile.ZipFile(archive, "w") as package:
            package.writestr("data.json", "{}")
        run = lambda: self.run_script(
            self.scripts["copy-latest.py"], APP_NAME="tdarr", SOURCE_DIR=str(self.source)
        )
        self.assertEqual(run().returncode, 0)
        destination = self.target / "tdarr/latest.zip"
        original = destination.read_bytes()
        stale = time.time() - 49 * 60 * 60
        os.utime(archive, (stale, stale))
        self.assertNotEqual(run().returncode, 0)
        self.assertEqual(destination.read_bytes(), original)
        archive.write_text("not a ZIP archive")
        self.assertNotEqual(run().returncode, 0)
        self.assertEqual(destination.read_bytes(), original)

    def serve_tdarr(self, write_archive):
        test = self

        class Tdarr(http.server.BaseHTTPRequestHandler):
            zipped = False

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", 0)))
                endpoint = self.path.rsplit("/", 1)[-1]
                if endpoint == "create-backup":
                    if write_archive:
                        with zipfile.ZipFile(test.source / "requested.zip", "w") as package:
                            package.writestr("DB2/SQL/database.db", "data")
                    Tdarr.zipped = True
                body = {"reset-backup-status": "OK", "create-backup": "true",
                        "get-backup-status": json.dumps([{"name": "Zip", "status": "Zipped"}] if Tdarr.zipped else [])}[endpoint].encode()
                self.send_response(200)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, *args):
                pass

        server = http.server.HTTPServer(("127.0.0.1", 0), Tdarr)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_port}/api/v2"

    def test_the_archive_it_requests_is_the_one_it_copies(self):
        older = self.source / "midnight.zip"
        with zipfile.ZipFile(older, "w") as package:
            package.writestr("DB2/SQL/database.db", "old")
        hour_ago = time.time() - 3600
        os.utime(older, (hour_ago, hour_ago))
        result = self.run_script(self.scripts["copy-latest.py"], APP_NAME="tdarr", SOURCE_DIR=str(self.source),
                                 BACKUP_API=self.serve_tdarr(write_archive=True))
        self.assertEqual(result.returncode, 0, result.stderr)
        with zipfile.ZipFile(self.target / "tdarr/latest.zip") as copied:
            self.assertEqual(copied.read("DB2/SQL/database.db"), b"data")

    def test_an_older_archive_does_not_stand_in_for_the_requested_one(self):
        with zipfile.ZipFile(self.source / "midnight.zip", "w") as package:
            package.writestr("DB2/SQL/database.db", "old")
        hour_ago = time.time() - 3600
        os.utime(self.source / "midnight.zip", (hour_ago, hour_ago))
        result = self.run_script(self.scripts["copy-latest.py"], APP_NAME="tdarr", SOURCE_DIR=str(self.source),
                                 BACKUP_API=self.serve_tdarr(write_archive=False))
        self.assertNotEqual(result.returncode, 0)
        self.assertFalse((self.target / "tdarr/latest.zip").exists())


if __name__ == "__main__":
    unittest.main()
