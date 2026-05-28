import unittest

import conftest_path  # pyright: ignore[reportUnusedImport]
import generate_image  # pyright: ignore[reportUnusedImport]


class SmokeImport(unittest.TestCase):
    def test_module_imports(self):
        self.assertTrue(hasattr(generate_image, "main"))


if __name__ == "__main__":
    unittest.main()
