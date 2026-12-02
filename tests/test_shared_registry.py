import asyncio
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from skill_trials.checks import Invalid
from skill_trials import registry as module


class SharedRegistryTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.directory = Path(temp.name)
        self.path = self.directory / "lock"
        plan = {
            "version": 1,
            "cases": [
                {
                    "id": "case",
                    "tool": "count",
                    "arguments": {},
                    "expect": {
                        "is_error": False,
                        "checks": [{"pointer": "", "equals": 1}],
                    },
                }
            ],
        }
        (self.directory / "plan.json").write_text(json.dumps(plan))
        self.data = {
            "version": 1,
            "bundles": {},
            "lock_file": "lock",
            "trials": {"trial": {"command": ["program"], "plan": "plan.json"}},
        }

    def load(self):
        config = self.directory / "registry.json"
        config.write_text(json.dumps(self.data))
        return module.load_registry(config)

    def test_unsupported_platform_only_rejects_opt_in(self):
        with patch.object(module, "fcntl", None):
            with self.assertRaisesRegex(Invalid, "POSIX flock"):
                self.load()
            self.assertFalse(self.path.exists())
            del self.data["lock_file"]
            self.assertIsNone(self.load().lock_file)

    @unittest.skipUnless(hasattr(module.fcntl, "flock"), "requires flock")
    async def test_file_lifetime_mode_and_descriptor_inheritance(self):
        registry = self.load()
        self.assertEqual(registry.lock_file, self.path)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.path.write_bytes(b"preserve these bytes")
        self.path.chmod(0o640)
        original = self.path.stat()
        registry = self.load()

        observed = []
        real_flock = module.fcntl.flock

        def observe(fd, operation):
            real_flock(fd, operation)
            observed.append(fd)

        async def target(*args, **kwargs):
            (fd,) = observed
            self.assertFalse(os.get_inheritable(fd))
            code = (
                "import os,sys\ntry: f=os.fstat(int(sys.argv[1]))\nexcept OSError: sys.exit(0)\n"
                "sys.exit(int((f.st_dev,f.st_ino)==tuple(map(int,sys.argv[2:]))))"
            )
            result = subprocess.run(
                [
                    sys.executable,
                    "-IB",
                    "-c",
                    code,
                    str(fd),
                    str(original.st_dev),
                    str(original.st_ino),
                ],
                close_fds=False,
                check=False,
                timeout=5,
            )
            self.assertEqual(result.returncode, 0)
            return {"status": "pass"}

        with patch.object(module.fcntl, "flock", observe), patch.object(
            module, "run", target
        ):
            self.assertEqual(await registry.replay("trial"), {"status": "pass"})
        self.assertEqual(self.path.stat().st_ino, original.st_ino)
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o640)
        self.assertEqual(self.path.read_bytes(), b"preserve these bytes")

    @unittest.skipUnless(hasattr(module.fcntl, "flock"), "requires flock")
    async def test_invalid_leaf_and_replaced_identity(self):
        real = self.directory / "data"
        real.write_bytes(b"original")
        self.path.symlink_to(real)
        with self.assertRaisesRegex(Invalid, "regular file"):
            self.load()
        self.path.unlink()
        os.mkfifo(self.path)
        with self.assertRaisesRegex(Invalid, "regular file"):
            self.load()
        self.path.unlink()
        registry = self.load()
        self.path.rename(self.directory / "old-lock")
        with self.assertRaisesRegex(Invalid, "lock_file"):
            await registry.replay("trial")
        self.assertFalse(self.path.exists())
        self.path.write_bytes(b"replacement")
        with patch.object(module, "run", new_callable=AsyncMock) as launch:
            with self.assertRaisesRegex(Invalid, "changed"):
                await registry.replay("trial")
            self.path.unlink()
            self.path.symlink_to(real)
            with self.assertRaisesRegex(Invalid, "regular file"):
                await registry.replay("trial")
            launch.assert_not_awaited()
        self.assertEqual(real.read_bytes(), b"original")

    @unittest.skipUnless(hasattr(module.fcntl, "flock"), "requires flock")
    async def test_shared_file_remains_available_after_error_and_cancellation(self):
        one = self.load()
        two = self.load()
        entered = asyncio.Event()

        async def hold(*args, **kwargs):
            entered.set()
            await asyncio.Event().wait()

        with patch.object(module, "run", hold):
            task = asyncio.create_task(one.replay("trial"))
            await asyncio.wait_for(entered.wait(), 2)
            with self.assertRaisesRegex(Invalid, "running"):
                await two.replay("trial")
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
        with patch.object(module, "run", side_effect=OSError("target failure")):
            with self.assertRaisesRegex(OSError, "target failure"):
                await two.replay("trial")
        with patch.object(module, "run", new_callable=AsyncMock, return_value="ok"):
            self.assertEqual(await one.replay("trial"), "ok")
