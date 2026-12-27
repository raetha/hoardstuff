"""numpy, for whatever calculates with pictures. Import it only where that is about to happen: it takes memory that most
workers never use. It gets one core, since the others are for whoever opens a page meanwhile."""

import os

os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")

import numpy as np  # noqa: E402

__all__ = ["np"]
