"""
Guards the Docker image against shipping without a module the service imports.

Found by the 2026-09-21 real-binary check: FC-1 (PR #228) added
`machine_classes.py`, which `cura_command.py` imports, but the Dockerfile's
explicit per-file COPY list was never updated -- the image built cleanly and
then every /analyze died with `ModuleNotFoundError: machine_classes`.
Nothing in the unit suite runs inside the image, so this checks the
Dockerfile text against the source tree instead.
"""

import os
import re
import unittest

_HERE = os.path.dirname(os.path.abspath(__file__))


def _copied_py_files() -> set[str]:
    copied: set[str] = set()
    with open(os.path.join(_HERE, "Dockerfile"), encoding="utf-8") as f:
        for line in f:
            line = line.strip()
            if not line.startswith("COPY ") or "--from=" in line:
                continue
            for token in line.split()[1:-1]:
                if token.endswith(".py"):
                    copied.add(token)
    return copied


def _service_modules() -> set[str]:
    return {
        name for name in os.listdir(_HERE)
        if name.endswith(".py") and not name.startswith("test_")
    }


class TestDockerfileCopiesEveryModule(unittest.TestCase):
    def test_every_service_module_is_copied_into_the_image(self):
        missing = _service_modules() - _copied_py_files()
        self.assertEqual(
            missing, set(),
            f"Dockerfile COPY list is missing service module(s) {sorted(missing)} -- "
            f"the image would start but fail at import time",
        )

    def test_every_local_import_of_main_is_copied(self):
        """Transitive check: every local module reachable by import from
        main.py must be in the COPY list (covers a module that is not
        itself a top-level file listed above, e.g. a future package)."""
        modules = {m[:-3] for m in _service_modules()}
        copied = {m[:-3] for m in _copied_py_files()}
        seen: set[str] = set()
        stack = ["main"]
        while stack:
            mod = stack.pop()
            if mod in seen or mod not in modules:
                continue
            seen.add(mod)
            with open(os.path.join(_HERE, mod + ".py"), encoding="utf-8") as f:
                src = f.read()
            for m in re.finditer(r"^\s*(?:from|import)\s+([a-zA-Z_][a-zA-Z_0-9]*)", src, re.M):
                stack.append(m.group(1))
        self.assertLessEqual(seen - copied, set(), f"reachable but not COPY'd: {sorted(seen - copied)}")


if __name__ == "__main__":
    unittest.main()
