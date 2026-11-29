"""Untyped legacy code. Expected: the two retry loops match in the "untyped" bucket.
`parse_config` has a different structure and does not match."""

import json
import time
import urllib.request


def fetch_json(url, attempts=3):
    last_error = None
    for attempt in range(attempts):
        try:
            with urllib.request.urlopen(url, timeout=10) as response:
                return json.loads(response.read())
        except OSError as error:
            last_error = error
            time.sleep(2 ** attempt)
    raise RuntimeError(f"giving up on {url}") from last_error


def fetch_text(address, retries=5):
    err = None
    for i in range(retries):
        try:
            with urllib.request.urlopen(address, timeout=30) as resp:
                return resp.read().decode()
        except OSError as e:
            err = e
            time.sleep(2 ** i)
    raise RuntimeError(f"cannot read {address}") from err


def parse_config(text):
    config = {}
    for line in text.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        key, _, value = line.partition("=")
        config[key.strip()] = value.strip()
    return config
