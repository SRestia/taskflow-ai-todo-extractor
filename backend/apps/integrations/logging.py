import logging
import re


class OAuthQueryFilter(logging.Filter):
    def filter(self, record):
        message = record.getMessage()
        record.msg = re.sub(r"([?&](?:code|state|error_description)=)[^&\s\"]*", r"\1[redacted]", message)
        record.args = ()
        return True
