import hashlib
import io
import tempfile
import unittest
from pathlib import Path
from waydroid_slack_mcp import core


class StageFile(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)/"outbox"

    def stage(self, name, data):
        return core.stage_file(self.root, name, io.BytesIO(data))

    def test_binary_roundtrip(self):
        raw = b"demo\0\xff\r\n"
        result = self.stage("sample.png", raw)
        self.assertEqual(result, {"status":"staged_local","name":"sample.png",
                                  "bytes":len(raw),"sha256":hashlib.sha256(raw).hexdigest()})
        self.assertEqual(core.attachments(self.root, ["sample.png"]), {"sample.png":raw})
        self.assertEqual((self.root/"sample.png").stat().st_mode & 0o777,0o600)

    def test_no_overwrite(self):
        self.stage("once.txt",b"first")
        with self.assertRaises(FileExistsError):
            self.stage("once.txt",b"second")
        self.assertEqual((self.root/"once.txt").read_bytes(),b"first")
        self.assertEqual(len(list(self.root.iterdir())),1)

    def test_invalid(self):
        for name,data in [("../outside.txt",b"x"),("no.exe",b"x"),("empty.txt",b""),
                          ("large.pdf",b"x"*(8*1024**2+1))]:
            with self.assertRaises(ValueError):
                self.stage(name,data)
        self.assertEqual(list(self.root.parent.rglob("*.*")),[])

    def test_cli_preview(self):
        import json
        import subprocess
        import sys
        script = ("from pathlib import Path; import sys; from waydroid_slack_mcp import server; "
                  "server.OUTBOX=Path(sys.argv.pop(1)); server.main()")
        def cli(data, *args):
            return subprocess.run([sys.executable, "-c", script, str(self.root), *args],
                                  input=data, capture_output=True, timeout=15)
        sample = b"synthetic file\n"
        first = cli(sample, "--stage-file", "sample.txt")
        self.assertEqual(json.loads(first.stdout)["bytes"],len(sample))
        duplicate = cli(b"different", "--stage-file", "sample.txt")
        self.assertNotEqual(duplicate.returncode, 0)
        self.assertIn(b"attachment_already_exists",duplicate.stderr)
        request = {"name":"slack_send_message","arguments":{"channel_id":"C12345678",
                   "message":"demo","files":["sample.txt"]}}
        preview = cli(json.dumps(request).encode(),"--preview")
        result = json.loads(preview.stdout)
        self.assertEqual(result["bytes"],{"sample.txt":len(sample)})
        self.assertEqual(result["digest"],core.digest(result["request"],{"sample.txt":sample}))
