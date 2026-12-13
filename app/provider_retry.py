"""Bounded retry delays honoring provider guidance without early retries."""
from datetime import datetime, timezone
from email.utils import parsedate_to_datetime
import math


def retry_delay(response, attempt, maximum):
    delays=[]
    header=response.headers.get('retry-after')
    if header:
        try: delays.append(float(header))
        except ValueError:
            try: delays.append((parsedate_to_datetime(header)-datetime.now(timezone.utc)).total_seconds())
            except (ValueError,TypeError,OverflowError): pass
    try:
        for detail in response.json().get('error',{}).get('details',[]):
            if detail.get('@type','').endswith('google.rpc.RetryInfo'):
                value=detail.get('retryDelay','')
                if isinstance(value,str) and value.endswith('s'): delays.append(float(value[:-1]))
    except (ValueError,TypeError,AttributeError): pass
    delays=[max(0,d) for d in delays if math.isfinite(d)]
    delay=max(delays) if delays else 0.5*2**attempt
    # Do not truncate a provider's wait and retry too early. Fail closed instead.
    return delay if delay<=maximum else None
