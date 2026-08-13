"""Scoped stand-ins for heavy third-party modules.

Several suites need matplotlib / plotly / sklearn / umap / networkx replaced by
MagicMocks so a module under test binds the mock at import time. They used to
do that by assigning into ``sys.modules`` at module scope and never undoing it,
which left the mocks installed for every test module imported afterwards. That
is what made unrelated suites pass or fail depending on file order, and what
made ``tests/visualization/test_visualization_advanced.py`` fall through to the
real ``umap`` and hang the whole run inside numba JIT.

Use :func:`mocked_modules` instead: it swaps the named entries in, then puts
exactly those entries back.
"""

import importlib
import sys
from contextlib import contextmanager
from unittest.mock import MagicMock

_ABSENT = object()


def make_mocks(*names):
    """Build a ``{module_name: MagicMock()}`` mapping for `names`."""
    return {name: MagicMock() for name in names}


def _purge(prefix):
    for name in [n for n in sys.modules if n == prefix or n.startswith(prefix + ".")]:
        del sys.modules[name]


@contextmanager
def mocked_modules(mapping, purge=None, purge_on_exit=True):
    """Swap `mapping` into ``sys.modules``, restoring only those keys after.

    Deliberately not ``patch.dict(sys.modules, ...)``: that restores by
    clearing the whole dict and re-applying a snapshot, which evicts every
    module imported inside the block as a side effect. Re-importing those then
    fails for C extensions with "cannot load module more than once per
    process" — ``numpy.fft`` trips over this. Touching only the named keys
    leaves the rest of the module cache intact.

    `purge` is a package prefix (e.g. ``"semantica.visualization"``) dropped
    from the module cache both before and after the block. Modules import
    their dependencies once, at import time, so whichever test file imported
    them first decides which mocks they are bound to forever after — the
    reason two files mocking the same libraries still interfered. Purging on
    entry gives this file a clean import under its own mocks.

    `purge_on_exit` additionally drops them again afterwards, so the next file
    re-imports for real. Leave it off when other files in the same directory
    already hold references to that subpackage: re-importing hands them a
    second, distinct module object, and `patch("pkg.mod.attr")` then patches a
    copy the code under test never sees.
    """
    saved = {name: sys.modules.get(name, _ABSENT) for name in mapping}
    sys.modules.update(mapping)
    if purge:
        _purge(purge)
    try:
        yield
    finally:
        for name, original in saved.items():
            if original is _ABSENT:
                sys.modules.pop(name, None)
            else:
                sys.modules[name] = original
        if purge and purge_on_exit:
            _purge(purge)
            # Re-import immediately, with the real dependencies back in place.
            # Purging alone is not enough: it leaves the subpackage absent, so
            # each later file re-imports it independently and ends up with a
            # distinct module object. `patch("pkg.mod.attr")` in one file then
            # targets a copy that another file's already-bound class never
            # consults. Repopulating here keeps exactly one canonical module.
            importlib.import_module(purge)


class ModuleMockMixin:
    """unittest mixin keeping `heavy_modules` mocked for each test method.

    Modules under test often import plotly/sklearn lazily inside the call being
    exercised, so the mocks must stay live for the test body, not merely for
    the import at the top of the test file.
    """

    heavy_modules: dict = {}

    def setUp(self):
        super().setUp()
        self._module_mocks = mocked_modules(self.heavy_modules)
        self._module_mocks.__enter__()
        self.addCleanup(self._module_mocks.__exit__, None, None, None)
