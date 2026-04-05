# Crowdmark Scraper & Archiver

A robust Python web scraper designed to download and fully archive your Crowdmark courses for offline viewing. 

Rather than saving raw PDFs or static screenshots, this tool actively traverses your Crowdmark student dashboard, dynamically renders figures, exports canvas elements, and rewrites HTML routing so you can navigate your grades and submitted assignments locally entirely offline.

---

## 🛠️ Getting Started

### Prerequisites
- Python 3.8 or higher.
- A valid Crowdmark student account.

### Installation

1. **Clone this repository** or **download `crowdmark_scraper.py`** to your local machine.
2. **Install the required Python packages**:
   ```bash
   pip install playwright beautifulsoup4
   ```
3. **Install the Playwright browser binaries**. (Playwright requires a headless Chromium binary to operate the DOM):
   ```bash
   playwright install chromium
   ```

---

## 💻 Usage

Run the script from your terminal:

```bash
python crowdmark_scraper.py
```

### What to expect:
1. A Chromium browser window will pop up.
2. Navigate the browser to sign in to your Crowdmark account using your university/institution credentials. *(Note: The script does not collect, log, or transmit your credentials. This authentication happens securely and entirely within your local browser instance.)*
3. Once the script detects a successful login and redirect to the Student Dashboard, it will automatically take over the instance.
4. The background workers will fire up and begin scraping the pages into the newly generated `myCrowdmark/` folder inside your working directory. 
5. Wait for the terminal to print **"Archival complete!"**
6. Open `myCrowdmark/index.html` in any web browser to view your offline course archive.

---


## 🚀 Features

- **Concurrent Scraping:** Uses `asyncio` and multiple worker tasks to crawl pages rapidly without overloading the browser context.
- **Offline HTML Routing:** Automatically rewrites internal links and pagination to point to downloaded local `.html` files.
- **Canvas Preservation:** Crowdmark heavily relies on HTML5 `<canvas>` elements for ink, grading, and annotations. The scraper injects JS to reliably convert them into base64 inline `<img>` tags for flawless offline viewing.
- **Auto-Expansion:** Automatically finds and clicks "Show" buttons to ensure hidden rubric figures and feedback are captured.
- **Cross-Platform:** Works seamlessly on Windows, macOS, and Linux.

## ⚙️ How It Works (Under the Hood)

If you are curious about what the archiver is doing while processing your pages:

1. **Authentication Bridge:** Employs a headed (visible) browser session at launch so you can safely bypass Single Sign-On (SSO) or multi-factor authentication (MFA) manually.
2. **Queueing System:** Discovers hyperlinks (assignments, midterms, pages) on the dashboard and queues them into an `asyncio.Queue` to be asynchronously plucked by background workers.
3. **DOM Manipulation:** 
   - Scrolls the page and awaits network idleness to trigger lazy-loaded assets.
   - Evaluates client-side JavaScript to mutate elusive `<canvas>` grading layers into standard transparent `<img src="data:image/png;base64,...">` tags.
4. **Link Relaying:** Uses `BeautifulSoup4` to parse the ripped HTML, swapping remote endpoint `href` properties to relative local paths (e.g., `href="../student_assessments_q1-54858.html"`).
5. **Pagination Bridging:** Patches embedded UI buttons (Next/Previous page) with local Javascript `onclick` events bypassing the need for an active web server.

## 🎛️ Configuration

You can tweak the archiver's behavior by modifying the constants at the top of the `crowdmark_scraper.py` file:

```python
# The maximum number of concurrent tabs running at once.
# Lower this if your computer runs out of memory or you get rate-limited.
CONCURRENCY = 4 

# The name of the output folder
BASE_DIR = Path("myCrowdmark")

# Strings within URLs that the scraper will refuse to touch
EXCLUDE_KEYWORDS = {"sign-out", "logout", "download", ".pdf"}
```
