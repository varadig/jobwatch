"""Tests for the database backups and the damaged-database handling."""
import os
import shutil
import sqlite3
import sys
import tempfile
import threading
import unittest
import urllib.error
import urllib.request
from datetime import date, timedelta
from http.server import ThreadingHTTPServer
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
os.environ.setdefault("JOBWATCH_DATA", tempfile.mkdtemp(prefix="jobwatch-test-"))
from jobwatch.db import database
from jobwatch.services import backup
from jobwatch.services.notify import notifier
from jobwatch.web import server


class BackupTest(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="jobwatch-backup-")
        self.addCleanup(shutil.rmtree, self.dir, True)
        patch = mock.patch.object(database, "path", os.path.join(self.dir, "jobs.db"))
        patch.start()
        self.addCleanup(patch.stop)
        database.init()
        database.migrate()

    def damage(self):
        con = sqlite3.connect(database.path)
        con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        con.close()
        with open(database.path, "r+b") as f:
            f.seek(4096)
            f.write(b"\xff" * (os.path.getsize(database.path) - 4096))

    def test_one_copy_a_day(self):
        con = database.connect()
        with con:
            con.execute("INSERT INTO jobs(id, title) VALUES('a', 'kept')")
        path = backup.make_backup()
        con.close()
        copy = sqlite3.connect(path)
        self.assertEqual(copy.execute("SELECT title FROM jobs").fetchone()[0], "kept")
        copy.close()
        self.assertIsNone(backup.make_backup())
        self.assertEqual(os.listdir(backup.backup_dir()), [os.path.basename(path)])

    def test_keeps_the_last_seven(self):
        start = date(2026, 1, 1)
        for i in range(10):
            backup.make_backup(start + timedelta(days=i))
        names = [os.path.basename(p) for p in backup.backups()]
        self.assertEqual(len(names), 7)
        self.assertEqual(names[0], "jobs-2026-01-10.db")
        self.assertEqual(names[-1], "jobs-2026-01-04.db")

    def test_damaged_database_keeps_the_old_copies(self):
        old = backup.make_backup(date(2026, 1, 1))
        self.damage()
        self.assertIsInstance(backup.backup_once(), sqlite3.DatabaseError)
        self.assertEqual(backup.backups(), [old])
        self.assertEqual(os.listdir(backup.backup_dir()), [os.path.basename(old)])

    def test_alert_is_pushed(self):
        with mock.patch.object(notifier, "push") as push:
            backup.alert_damaged(sqlite3.DatabaseError("malformed"))
        self.assertIn("malformed", push.call_args[0][2])

    def test_damaged_database_serves_an_error_page(self):
        self.assertIsNone(server.open_database())
        self.damage()
        error = server.open_database()
        self.assertIsInstance(error, sqlite3.DatabaseError)
        with mock.patch.object(server.DamagedHandler, "error", error):
            httpd = ThreadingHTTPServer(("127.0.0.1", 0), server.DamagedHandler)
            threading.Thread(target=httpd.serve_forever, daemon=True).start()
            try:
                with self.assertRaises(urllib.error.HTTPError) as got:
                    urllib.request.urlopen("http://127.0.0.1:%d/" % httpd.server_address[1], timeout=10)
                self.assertEqual(got.exception.code, 503)
                self.assertIn("Sérült az adatbázis".encode(), got.exception.read())
            finally:
                httpd.shutdown()
                httpd.server_close()


if __name__ == "__main__":
    unittest.main()
