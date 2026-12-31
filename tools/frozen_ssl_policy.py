"""Include an interpreter's required SSL policy file when freezing it.

Do not change TLS verification. Stock Python does not need this extra file.
Some managed Python runtimes reference a policy file beside ssl.py at runtime.
"""
from pathlib import Path


def ssl_policy_data(ssl_module):
    method = getattr(ssl_module.SSLContext, "__new__", None)
    code = getattr(method, "__code__", None)
    name = "codex-rejected-cas.pem"
    if code is None or name not in code.co_consts:
        return []
    path = Path(ssl_module.__file__).resolve().with_name(name)
    if not path.is_file():
        raise FileNotFoundError(f"SSL runtime requires its policy file: {path}")
    return [(str(path), ".")]

