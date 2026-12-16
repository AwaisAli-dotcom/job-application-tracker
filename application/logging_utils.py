"""Useful production diagnostics without request values or exception payloads."""

import copy
import logging
from pathlib import Path
import re
import time
import traceback


def safe_exception(exc_info):
    exception_type, _, tb = exc_info
    frames = traceback.extract_tb(tb)
    locations = '\n'.join(f'  {Path(frame.filename).name}:{frame.lineno} in {frame.name}' for frame in frames)
    return f'{exception_type.__module__}.{exception_type.__name__} (details redacted)\n{locations}'


class SafeFormatter(logging.Formatter):
    converter = time.gmtime

    def formatException(self, exc_info):
        return safe_exception(exc_info)

    def format(self, record):
        record = copy.copy(record)
        request = getattr(record, 'request', None)
        if request is not None:
            match = getattr(request, 'resolver_match', None)
            route = getattr(match, 'route', None) or '<unmatched route>'
            message = f'HTTP status={getattr(record, "status_code", "unknown")} route={route}'
        elif record.name.startswith('django.db.backends'):
            message = 'Database operation failed.'
        elif record.name.startswith('django.contrib.auth') and record.exc_info:
            message = 'Account email delivery failed.'
        else:
            message = record.getMessage()
            message = re.sub(r'https?://\S+', '[URL redacted]', message)
            message = re.sub(r'[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}', '[email redacted]', message)
            message = re.sub(
                r'(?i)\b(password|secret|token|api[_-]?key|authorization|cookie|database_url)\b\s*[:=]\s*\S+',
                r'\1=[redacted]', message,
            )
        record.msg, record.args = message, ()
        record.exc_text = None
        record.stack_info = None
        return super().format(record)
