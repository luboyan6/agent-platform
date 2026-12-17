FROM xiaoe/internal-gateway:2026.12.16-01

# Use the browser revision pinned by the application image's Playwright package.
ENV PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright
RUN /app/backend/.venv/bin/python -m playwright install --with-deps chromium \
    && apt-get install -y --no-install-recommends fonts-noto-cjk \
    && rm -rf /var/lib/apt/lists/*

# Exercise the same headless launch path that the Gateway uses.
RUN --network=none /app/backend/.venv/bin/python - <<'PY'
from playwright.sync_api import sync_playwright

with sync_playwright() as playwright:
    browser = playwright.chromium.launch(headless=True)
    page = browser.new_page()
    page.set_content("<button onclick=\"this.textContent='完成'\">测试</button>")
    page.get_by_text("测试").click()
    assert page.locator("button").inner_text() == "完成"
    print("Chromium", browser.version)
    browser.close()
PY
