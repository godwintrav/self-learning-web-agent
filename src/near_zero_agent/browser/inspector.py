from datetime import datetime, timezone
from playwright.async_api import Page
from near_zero_agent.models.page import FormField, LocatorCandidate, PageSnapshot


async def inspect_page(page: Page) -> PageSnapshot:
    """Extract a compact, structured view of visible form controls."""
    data = await page.locator("input, textarea, select, button").evaluate_all(
        """elements => elements.filter(el => {
          const style = window.getComputedStyle(el);
          const rect = el.getBoundingClientRect();
          return style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0;
        }).map(el => {
          const id = el.id || null;
          const labels = el.labels ? Array.from(el.labels).map(label => label.innerText.trim()).filter(Boolean) : [];
          const aria = el.getAttribute('aria-label');
          const labelledBy = el.getAttribute('aria-labelledby');
          const labelledText = labelledBy ? labelledBy.split(/\\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ').trim() : '';
          const options = el.tagName === 'SELECT' ? Array.from(el.options).map(o => o.text.trim()).filter(Boolean) : [];
          return {
            tag: el.tagName.toLowerCase(), type: el.getAttribute('type') || el.tagName.toLowerCase(),
            id, name: el.getAttribute('name'), placeholder: el.getAttribute('placeholder'),
            label: labels[0] || aria || labelledText || null,
            required: Boolean(el.required || el.getAttribute('aria-required') === 'true'),
            options, testId: el.getAttribute('data-testid')
          };
        })"""
    )

    fields: list[FormField] = []
    for item in data:
        locators: list[LocatorCandidate] = []
        if item.get("label"):
            locators.append(LocatorCandidate(strategy="label", value=item["label"]))
        if item.get("name"):
            locators.append(LocatorCandidate(strategy="css", value=f'[name="{item["name"]}"]'))
        if item.get("testId"):
            locators.append(LocatorCandidate(strategy="test_id", value=item["testId"]))
        if item.get("placeholder"):
            locators.append(LocatorCandidate(strategy="placeholder", value=item["placeholder"]))
        fields.append(FormField(
            label=item.get("label"),
            name=item.get("name"),
            input_type=item.get("type", "unknown"),
            required=item.get("required", False),
            options=item.get("options", []),
            locators=locators,
        ))

    return PageSnapshot(
        url=page.url,
        title=await page.title(),
        page_text=(await page.locator("body").inner_text())[:12000],
        fields=fields,
        captured_at=datetime.now(timezone.utc).isoformat(),
    )
