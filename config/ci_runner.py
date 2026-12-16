from django.test.runner import DiscoverRunner

from scripts.ci_test_runner import SafeTextTestRunner


class SafeDiscoverRunner(DiscoverRunner):
    test_runner = SafeTextTestRunner

    def __init__(self, *args, **kwargs):
        kwargs['buffer'] = True
        super().__init__(*args, **kwargs)
