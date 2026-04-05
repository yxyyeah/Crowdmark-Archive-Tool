"""
Crowdmark Scraper and Archiver

This module provides a concurrent web scraper designed to archive Crowdmark
courses locally. It handles authentication, pagination, inline canvas rendering,
link rewriting, and offline HTML packaging.
"""

import asyncio
import logging
import re
from pathlib import Path
from typing import Set, Tuple
from urllib.parse import urljoin, urlparse

from bs4 import BeautifulSoup, Tag
from playwright.async_api import (
    async_playwright,
    BrowserContext,
    Page,
)

# --- Configuration ---
BASE_DIR = Path("myCrowdmark")
SRC_DIR = BASE_DIR / "src"

# Setup directories immediately
BASE_DIR.mkdir(parents=True, exist_ok=True)
SRC_DIR.mkdir(parents=True, exist_ok=True)

START_URL = "https://app.crowdmark.com/student/courses"
DOMAIN = "app.crowdmark.com"
EXCLUDE_KEYWORDS = {"sign-out", "logout", "download", ".pdf"}
CONCURRENCY = 4

# Initialize logging
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(message)s",
    datefmt="%Y-%m-%d %H:%M:%S",
)
logger = logging.getLogger(__name__)


class CrowdmarkScraper:
    """A concurrent web scraper for archiving Crowdmark courses."""

    def __init__(self, concurrency: int = CONCURRENCY):
        self.concurrency = concurrency
        self.visited_urls: Set[str] = set()
        self.queued_urls: Set[str] = {START_URL}
        self.queue: asyncio.Queue[Tuple[str, int]] = asyncio.Queue()
        self.queue.put_nowait((START_URL, 0))

    @staticmethod
    def get_local_filename(url: str) -> str:
        """
        Converts a URL path to a safe local filename.

        Args:
            url (str): The URL to convert.

        Returns:
            str: A safe `.html` filename.
        """
        parsed = urlparse(url)
        path = parsed.path.strip("/")
        if not path:
            return "index.html"
        clean_path = re.sub(r"[^a-zA-Z0-9\-]", "_", path)
        return f"{clean_path}.html"

    async def _rewind_to_page_one(self, page: Page, worker_id: int) -> None:
        """
        Ensures the page starts at pagination index 1 (Crowdmark occasionally
        remembers state and opens at later pages).
        """
        while True:
            try:
                page_input_el = page.locator(".cm-paginator__input").first
                if await page_input_el.is_visible():
                    current_pg_text = await page_input_el.input_value()
                    if current_pg_text.strip() == "1":
                        break

                    prev_el = page.locator(".cm-paginator__prev").first
                    if await prev_el.is_visible():
                        logger.debug(f"[Worker {worker_id}] Rewinding from page {current_pg_text}.")
                        await prev_el.click(timeout=2000)
                        await page.wait_for_load_state("networkidle", timeout=10000)
                        await asyncio.sleep(2)
                        continue
            except Exception:
                pass
            break

    async def _expand_figures(self, page: Page) -> None:
        """Clicks all 'Show' buttons on the page to expand hidden figures."""
        show_elements = await page.get_by_text("Show", exact=True).all()
        for el in show_elements:
            try:
                if await el.is_visible():
                    await el.click(timeout=2000)
                    await asyncio.sleep(1)
            except Exception:
                pass

    async def _convert_canvases_to_images(self, page: Page) -> None:
        """Converts <canvas> elements to base64 inline <img> elements."""
        await page.evaluate("""
            document.querySelectorAll('canvas').forEach(canvas => {
                try {
                    const img = document.createElement('img');
                    img.src = canvas.toDataURL('image/png');
                    img.style.cssText = canvas.style.cssText;
                    img.className = canvas.className;
                    canvas.replaceWith(img);
                } catch(e) { console.log("Failed to export canvas"); }
            });
        """)

    def _fix_image_links(self, soup: BeautifulSoup, current_url: str) -> None:
        """Converts relative image paths to absolute URLs."""
        for img in soup.find_all("img"):
            src = img.get("src")
            if not src or src.startswith("data:"):
                continue
            img["src"] = urljoin(current_url, src)

    def _extract_and_rewrite_links(
        self, soup: BeautifulSoup, current_url: str, current_depth: int
    ) -> None:
        """
        Extracts valid links for scraping, queues them, and rewrites the
        HTML `href` attributes to point to local offline files.
        """
        current_file_name = self.get_local_filename(current_url)
        in_base_dir = current_file_name.startswith("index.html")

        for link in soup.find_all("a", href=True):
            href = link["href"]
            absolute_url = urljoin(current_url, href)
            parsed_url = urlparse(absolute_url)

            if parsed_url.netloc == DOMAIN:
                clean_url = absolute_url.split("#")[0]
                
                # Filter out excluded keywords
                if not any(excluded in clean_url.lower() for excluded in EXCLUDE_KEYWORDS):
                    # Queue new URLs
                    if clean_url not in self.visited_urls and clean_url not in self.queued_urls:
                        self.queued_urls.add(clean_url)
                        self.queue.put_nowait((clean_url, current_depth + 1))

                    # Rewrite href for local offline viewing
                    target_file_name = self.get_local_filename(clean_url)
                    target_in_base = target_file_name.startswith("index.html")

                    if in_base_dir:
                        link["href"] = target_file_name if target_in_base else f"src/{target_file_name}"
                    else:
                        link["href"] = f"../{target_file_name}" if target_in_base else target_file_name

    def _fix_pagination_html(
        self, soup: BeautifulSoup, current_url: str, page_number: int, total_pages: int
    ) -> None:
        """Modifies HTML pagination controls to navigate local pages."""
        base_filename = self.get_local_filename(current_url)
        next_file = base_filename.replace(".html", f"_page{page_number + 1}.html")
        prev_file = (
            base_filename
            if page_number == 2
            else base_filename.replace(".html", f"_page{page_number - 1}.html")
        )

        for paginator in soup.find_all("div", class_=lambda c: c and "cm-paginator" in c):
            prev_btn = paginator.find("button", class_=lambda c: c and "cm-paginator__prev" in c)
            next_btn = paginator.find("button", class_=lambda c: c and "cm-paginator__next" in c)

            if isinstance(prev_btn, Tag):
                if page_number > 1:
                    prev_btn.attrs.pop("disabled", None)
                    prev_btn["onclick"] = f"window.location.href='{prev_file}';"
                    prev_btn["style"] = "cursor: pointer;"
                else:
                    prev_btn["disabled"] = "disabled"

            if isinstance(next_btn, Tag):
                if page_number < total_pages:
                    next_btn.attrs.pop("disabled", None)
                    next_btn["onclick"] = f"window.location.href='{next_file}';"
                    next_btn["style"] = "cursor: pointer;"
                else:
                    next_btn["disabled"] = "disabled"

            page_input = paginator.find("input", class_=lambda c: c and "cm-paginator__input" in c)
            if isinstance(page_input, Tag):
                page_input["value"] = str(page_number)
                page_input["readonly"] = "readonly"

        # Remove "Show" buttons from the raw HTML output as they are expanded
        for element in soup.find_all("button"):
            if element.get_text(strip=True) == "Show":
                element.decompose()

    def _save_html(self, soup: BeautifulSoup, current_url: str, page_number: int) -> None:
        """Saves the modified BeautifulSoup tree to disk."""
        base_filename = self.get_local_filename(current_url)
        suffix = f"_page{page_number}" if page_number > 1 else ""
        local_filename = base_filename.replace(".html", f"{suffix}.html")

        is_index = local_filename.startswith("index")
        save_dir = BASE_DIR if is_index else SRC_DIR
        save_dir.mkdir(parents=True, exist_ok=True)
        save_path = save_dir / local_filename

        with save_path.open("w", encoding="utf-8") as f:
            f.write(str(soup))

    async def _worker(self, worker_id: int, context: BrowserContext) -> None:
        """Background worker that continuously fetches and processes URLs."""
        page = await context.new_page()

        while True:
            try:
                current_url, current_depth = await asyncio.wait_for(
                    self.queue.get(), timeout=10.0
                )
            except asyncio.TimeoutError:
                logger.info(f"[Worker {worker_id}] Idle timeout reached. Shutting down.")
                break

            if current_url in self.visited_urls:
                self.queue.task_done()
                continue

            logger.info(f"[Worker {worker_id}] Capturing (Depth {current_depth}): {current_url}")
            self.visited_urls.add(current_url)

            try:
                await page.goto(current_url)
                await page.wait_for_load_state("networkidle", timeout=15000)
                await asyncio.sleep(2)

                await self._rewind_to_page_one(page, worker_id)

                page_number = 1
                while True:
                    await self._expand_figures(page)
                    
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await asyncio.sleep(1)
                    await page.wait_for_load_state("networkidle", timeout=5000)

                    await self._convert_canvases_to_images(page)

                    # Determine total pages
                    total_pages = page_number
                    try:
                        last_num_el = page.locator(".cm-paginator__last-num").first
                        if await last_num_el.is_visible():
                            total_text = await last_num_el.inner_text()
                            total_pages = int(total_text.strip())
                    except Exception:
                        pass

                    # Extract raw DOM and parse with BS4
                    raw_html = await page.content()
                    # Execute CPU-bound BS4 parsing inside a thread executor to avoid blocking the event loop
                    soup = await asyncio.to_thread(BeautifulSoup, raw_html, "html.parser")

                    # Process HTML Content
                    self._fix_image_links(soup, current_url)
                    self._extract_and_rewrite_links(soup, current_url, current_depth)
                    self._fix_pagination_html(soup, current_url, page_number, total_pages)
                    
                    # File I/O within thread to avoid blocking Event Loop
                    await asyncio.to_thread(self._save_html, soup, current_url, page_number)

                    # Pagination Traversal
                    has_next_page = page_number < total_pages
                    next_elements = await page.get_by_role(
                        "button", name=re.compile(r"next page", re.IGNORECASE)
                    ).all()

                    clicked_next = False
                    if has_next_page:
                        for el in next_elements:
                            try:
                                if await el.is_visible():
                                    await el.click(timeout=2000)
                                    await page.wait_for_load_state("networkidle", timeout=15000)
                                    await asyncio.sleep(2)
                                    clicked_next = True
                                    page_number += 1
                                    break
                            except Exception:
                                pass

                    if not clicked_next:
                        break

            except Exception as e:
                logger.error(f"[Worker {worker_id}] Error capturing {current_url}: {e}", exc_info=True)
            finally:
                self.queue.task_done()

        await page.close()

    async def start(self) -> None:
        """Initializes the browser context, logs user in, and coordinates workers."""
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=False)
            context = await browser.new_context()
            login_page = await context.new_page()

            logger.info("Browser opened. Please log in to Crowdmark.")
            await login_page.goto("https://app.crowdmark.com/sign-in")
            await login_page.wait_for_url(f"**{START_URL}**", timeout=300000)
            logger.info("Login successful! Firing up the workers...")

            await login_page.close()

            tasks = []
            for i in range(self.concurrency):
                task = asyncio.create_task(self._worker(i + 1, context))
                tasks.append(task)

            # Wait for all URLs to be processed
            await self.queue.join()

            # Clean shutdown of workers after queue drains
            for task in tasks:
                task.cancel()

            await asyncio.gather(*tasks, return_exceptions=True)

            logger.info("Archival complete! All files saved locally.")
            await browser.close()


def main() -> None:
    """Entrypoint for the package when run as a script."""
    scraper = CrowdmarkScraper()
    try:
        asyncio.run(scraper.start())
    except KeyboardInterrupt:
        logger.info("Scraper forcefully interrupted by user.")


if __name__ == "__main__":
    main()
