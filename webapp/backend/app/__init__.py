import os

# NumPy's BLAS reserves about 30 MB per CPU thread as soon as it is imported (600 MB on a
# 20-thread PC), and nothing here multiplies large matrices. Must run before NumPy is imported.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
