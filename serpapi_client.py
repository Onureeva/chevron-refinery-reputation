"""Minimal SerpApi client with an on-disk cache and a search budget.

Every response is cached in data/raw/serpapi_cache/, so re-running a collector
costs no searches. The budget stops a run before it exceeds the free plan.
"""
import hashlib
import json
import time

import requests

from settings import RAW_DIR, get_secret

CACHE_DIR = RAW_DIR / "serpapi_cache"
CACHE_DIR.mkdir(parents=True, exist_ok=True)
ENDPOINT = "https://serpapi.com/search.json"


class BudgetExceeded(Exception):
    pass


class SerpApi:
    def __init__(self, budget: int):
        self.key = get_secret("SERPAPI_KEY")
        self.budget = budget
        self.used = 0      # paid searches made in this run (cache hits are free)

    def search(self, **params) -> dict:
        params = {"hl": "en", "gl": "us", **params}
        cache_key = hashlib.md5(json.dumps(params, sort_keys=True).encode()).hexdigest()
        cache_file = CACHE_DIR / f"{cache_key}.json"
        if cache_file.exists():
            try:
                return json.loads(cache_file.read_text())
            except ValueError:          # corrupted by an interrupted run -> search again
                cache_file.unlink()
        if self.used >= self.budget:
            raise BudgetExceeded(f"search budget of {self.budget} reached")
        r = requests.get(ENDPOINT, params={**params, "api_key": self.key}, timeout=60)
        self.used += 1
        data = r.json()
        if "error" in data:
            # "no results" is a normal answer; anything else is a real problem
            if "hasn't returned any results" not in data["error"]:
                print(f"  SerpApi error: {data['error']}")
            data = {"_empty": True}
        tmp = cache_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(data))
        tmp.replace(cache_file)
        time.sleep(0.5)
        return data


def date_range_tbs(first, last) -> str:
    """Google 'custom date range' filter."""
    return f"cdr:1,cd_min:{first.month}/{first.day}/{first.year},cd_max:{last.month}/{last.day}/{last.year}"
