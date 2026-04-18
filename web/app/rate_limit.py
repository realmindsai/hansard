import time
from collections import defaultdict

_last: dict[str, float] = defaultdict(float)

def allow(ip: str, interval: float) -> bool:
    now = time.time()
    if now - _last[ip] < interval:
        return False
    _last[ip] = now
    return True
