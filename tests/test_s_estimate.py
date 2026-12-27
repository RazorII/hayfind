"""test_s_estimate.py: hayfind.estimate on /usr/bin/python3: the count of the files in the chosen folders, the sampler
and its temporary folder, the estimate, and the one-shot job.

    scripts/run-tests.sh test_s_estimate

The checks are in _estimate_checks.py; test_v_estimate runs them on the other interpreter.
"""
from __future__ import annotations

import unittest

from _harness import require_temp_home    # noqa: E402

require_temp_home("test_s_estimate")

import _estimate_checks as K              # noqa: E402


class TestCount(K.CountChecks, unittest.TestCase):
    pass


class TestEstimate(K.EstimateChecks, unittest.TestCase):
    pass


class TestSample(K.SampleChecks, unittest.TestCase):
    pass


class TestJob(K.JobChecks, unittest.TestCase):
    pass


class TestSetup(K.SetupChecks, unittest.TestCase):
    pass


class TestCompare(K.CompareChecks, unittest.TestCase):
    pass


if __name__ == "__main__":
    unittest.main()
