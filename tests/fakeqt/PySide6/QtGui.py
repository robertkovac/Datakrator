from ._fake import *  # noqa: F401,F403
from ._fake import Base as _Base


def __getattr__(name):
    if name.startswith("__"):
        raise AttributeError(name)
    cls = type(name, (_Base,), {})
    globals()[name] = cls
    return cls
