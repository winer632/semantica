"""Session-wide test configuration.

Pins OpenMP to a single thread before anything imports a native library.

Several dependencies bundle their own OpenMP runtime (faiss ships
``libomp.dylib``; torch, sklearn and onnxruntime each link one too). With
OpenMP threads already spawned, the first ``fork()`` in the embedding path --
joblib/loky starting a worker pool -- crashes the interpreter outright:

    Fatal Python error: Segmentation fault

The crash needed two test files in the same process to show up, in this order:
``tests/change_management/test_audit_trail.py`` and then
``tests/test_embedding_providers.py``. Either one alone passes, so it read as a
flaky suite rather than a real constraint, and `pytest tests/` died at ~75%
with no failing test to point at.

This has to happen at import time, before numpy/torch/faiss load: OpenMP reads
the variable when its runtime initialises and ignores later changes. Setting it
here rather than in the environment keeps a plain ``pytest tests/`` working
without every contributor having to know about it.
"""

import os

os.environ.setdefault("OMP_NUM_THREADS", "1")
