"""Architecture guard: domain/application must not depend on outer layers."""
import ast
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def imports_of(path):
    with open(path, "r", encoding="utf-8") as handle:
        tree = ast.parse(handle.read(), filename=path)
    result = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            result.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            if node.level:
                package = os.path.relpath(os.path.dirname(path), ROOT).replace(os.sep, ".")
                parts = package.split(".")
                base = parts[: len(parts) - node.level + 1]
                module = ".".join(base + ([node.module] if node.module else []))
                result.append(module)
            else:
                result.append(node.module or "")
    return result


class LayeringTests(unittest.TestCase):
    def test_domain_is_inner(self):
        forbidden = ("hci_analyzer.application", "hci_analyzer.infrastructure",
                     "hci_analyzer.presentation", "tkinter", "mmap", "csv", "os")
        base = os.path.join(ROOT, "hci_analyzer", "domain")
        for directory, _, files in os.walk(base):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(directory, name)
                for module in imports_of(path):
                    self.assertFalse(
                        module == "os" or module.startswith(forbidden),
                        "%s imports forbidden %s" % (path, module))
                    self.assertFalse(module.startswith("os."),
                                     "%s imports forbidden %s" % (path, module))

    def test_application_has_no_ui_or_adapters(self):
        forbidden = ("hci_analyzer.infrastructure", "hci_analyzer.presentation",
                     "tkinter", "mmap")
        base = os.path.join(ROOT, "hci_analyzer", "application")
        for directory, _, files in os.walk(base):
            for name in files:
                if not name.endswith(".py"):
                    continue
                path = os.path.join(directory, name)
                for module in imports_of(path):
                    self.assertFalse(module.startswith(forbidden),
                                     "%s imports forbidden %s" % (path, module))


if __name__ == "__main__":
    unittest.main()
