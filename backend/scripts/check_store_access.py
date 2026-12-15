"""Can this server open Amazon, Noon and Jumia? Run it on the server, in the API container:

    docker compose exec api python scripts/check_store_access.py
    docker compose exec api python scripts/check_store_access.py "https://www.amazon.eg/dp/B0..."   # also one product

It says whether Chrome-like fetching (curl_cffi) is installed, and whether each store answered, asked for a robot check,
or did not answer. A store that refuses a server is common on cloud servers (AWS, Google Cloud, ...): their addresses
are known to the stores' bot protection. Products from such a store are imported with "Import from your browser" in the
import dialog, which reads the page in the person's own browser.
"""
import asyncio
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))  # the backend folder, wherever this is run from
from app.services.product_import import web  # noqa: E402

HOMES = {"Amazon": "https://www.amazon.eg/", "Noon": "https://www.noon.com/egypt-en/", "Jumia": "https://www.jumia.com.eg/"}
ADVICE = {
    "store_blocked": "the store refuses this server (robot check)",
    "fetch_failed": "the store does not answer this server",
    "not_a_product": "the page does not exist",
}


async def check(name: str, url: str) -> str:
    started = time.monotonic()
    async with web.client() as http:
        try:
            _, page = await asyncio.wait_for(web.get_text(http, url, tuple(d for ds in web.STORES.values() for d in ds)), 45)
        except asyncio.TimeoutError:
            return f"✗ {name:<7} {url}\n    no answer in 45 s\n    → the store does not answer this server"
        except web.ImportProblem as problem:
            return f"✗ {name:<7} {url}\n    {problem}\n    → {ADVICE.get(problem.reason, problem.reason)}"
    return f"✓ {name:<7} {url}\n    opens ({len(page) // 1024} KB in {time.monotonic() - started:.1f} s)"


async def main(links: list[str]) -> int:
    if web.BrowserSession is None:
        print("✗ curl_cffi is NOT installed: store pages are fetched like a script, which Amazon and Noon block.\n"
              "  Fix: rebuild the API image (docker compose build api && docker compose up -d api).")
    else:
        print("✓ curl_cffi is installed: store pages are fetched like Chrome.")
    targets = list(HOMES.items()) + [(web.source_of(link) or "link", link) for link in links]
    results = await asyncio.gather(*(check(name.title(), url) for name, url in targets))
    print("\n".join(results))
    if any(line.startswith("✗") for line in results):
        print("\nA store that refuses this server still works with “Import from your browser” in the import dialog.")
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
