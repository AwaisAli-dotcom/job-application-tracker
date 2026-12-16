"""Report test outcomes and source locations, never captured HTML or test tokens."""

import unittest

from application.logging_utils import safe_exception


class SafeTextTestResult(unittest.TextTestResult):
    def getDescription(self, test):
        return getattr(test, 'test_case', test).id()

    def _exc_info_to_string(self, err, test):
        return safe_exception(err)

    def addError(self, test, err):
        super().addError(test, err)
        self._mirrorOutput = False

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self._mirrorOutput = False

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        self._mirrorOutput = False


class SafeTextTestRunner(unittest.TextTestRunner):
    resultclass = SafeTextTestResult
