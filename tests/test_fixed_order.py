"""No matrix product in the package: every sum of products adds in a fixed order.

A matrix product (`@`, `dot`, `einsum`, ...) is computed by the BLAS library, which picks its order of
additions for the processor and the thread count, so an x86 desktop and an Arm server can write
different last digits from the same archive. The package sums through
`traceconomics.local.fixed_sums` instead; this keeps a new product from slipping in."""

from pathlib import Path

import pytest
from sensors import matrix_products, tracked_files

pytestmark = pytest.mark.repository

ROOT = Path(__file__).resolve().parent.parent


def test_the_package_has_no_matrix_product():
    """PY-FIXED-001: The package has no matrix product, so every machine adds in the same order

    Given every Python file of the repository under src/traceconomics
    When each is scanned for `@` and for calls of dot, matmul, einsum, inner, tensordot, vdot or multi_dot
    Then none is found
    """
    files = [f for f in tracked_files(ROOT) if f.startswith("src/traceconomics/") and f.endswith(".py")]
    assert files and matrix_products(ROOT, files) == []
