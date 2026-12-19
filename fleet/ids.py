import secrets
import time


def new_task_id() -> str:
    return time.strftime("t_%Y%m%dT%H%M%S", time.gmtime()) + "_" + secrets.token_hex(4)
