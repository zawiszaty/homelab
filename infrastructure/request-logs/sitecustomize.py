"""Subscribe to Bazarr's Flask signal once its bundled libraries are present."""
import os
import re
import sys

_PARENT = re.compile(r"00-([a-f0-9]{32})-([a-f0-9]{16})-0[01]")


def log_response(sender, response, **kwargs):
    try:
        from flask import request
        match = _PARENT.fullmatch(request.headers.get("traceparent", ""))
        if match and all(int(part, 16) for part in match.groups()):
            print(f"request_complete trace_id={match[1]} status={response.status_code}", flush=True)
    except Exception:
        # Never change the response because a diagnostic failed.
        pass


if os.path.basename(sys.argv[0]) == "main.py":
    sys.path.append("/app/bazarr/bin/libs")
    try:
        from flask import request_finished
        request_finished.connect(log_response, weak=False)
    finally:
        sys.path.pop()
