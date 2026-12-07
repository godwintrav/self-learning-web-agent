from datetime import UTC, datetime

from playwright.async_api import Page

from near_zero_agent.models.page import FormField, LocatorCandidate, PageSnapshot


async def inspect_page(page: Page) -> PageSnapshot:
    """Extract a compact, structured view of visible form controls."""
    data = await page.locator("input, textarea, select, button").evaluate_all(
        """elements => elements.filter(el => {
          const style = window.getComputedStyle(el);
          const rect = el.getBoundingClientRect();
          const labeledCheckbox = el.type === 'checkbox' && (el.required
            || el.getAttribute('aria-required') === 'true') && !el.disabled
            && Array.from(el.labels || []).some(label =>
              label.checkVisibility() && label.getClientRects().length && label.innerText.trim());
          return labeledCheckbox || (el.type === 'file' && !el.disabled && el.parentElement?.checkVisibility()) || (style.visibility !== 'hidden' && style.display !== 'none' && rect.width > 0 && rect.height > 0);
        }).flatMap((el, _, visible) => {
          const checkboxGroup = el.type === 'checkbox'
            ? el.closest('[role="group"][aria-labelledby]') : null;
          const groupUi = checkboxGroup?.getAttribute('data-ui');
          const checkboxes = groupUi && !checkboxGroup.querySelector('[role="group"]')
            ? [...checkboxGroup.querySelectorAll('input[type=checkbox]')] : [];
          const groupLabel = document.getElementById(checkboxGroup?.getAttribute('aria-labelledby'))
            ?.innerText.trim();
          if (groupLabel && checkboxes.length > 1 && checkboxes.every(box => visible.includes(box))) {
            if (checkboxes[0] !== el) return [];
            return {
              role: 'checkbox_group', name: groupUi, label: groupLabel,
              nameSelector: '[role="group"][data-ui="' + CSS.escape(groupUi) + '"] input[type=checkbox]',
              required: checkboxGroup.getAttribute('aria-required') === 'true'
                || checkboxes.some(box => box.required),
              options: checkboxes.map(box => box.labels?.[0]?.innerText.trim() || box.value)
            };
          }
          const radios = el.type === 'radio' && el.name
            ? visible.filter(r => r.type === 'radio' && r.name === el.name && r.form === el.form)
            : [];
          if (radios.length && radios[0] !== el) return [];
          let group = el.parentElement;
          if (radios.length) {
            while (group && !radios.every(r => group.contains(r))) group = group.parentElement;
          }
          const wrapper = radios.length ? group?.parentElement : el.parentElement;
          const preceding = wrapper?.previousElementSibling?.innerText?.trim();
          const question = radios.length
            ? (group?.closest('fieldset')?.querySelector('legend')?.innerText?.trim() || preceding)
            : null;

          const id = el.id ? '#' + CSS.escape(el.id) : null;
          const labels = el.labels ? Array.from(el.labels).map(label => label.innerText.trim()).filter(Boolean) : [];
          const aria = el.getAttribute('aria-label');
          const uploadGroup = el.type === 'file' ? el.closest('[role="group"], fieldset') : null;
          const uploadLabel = uploadGroup?.querySelector('legend, label')?.innerText;
          const fileUi = el.type === 'file' && el.getAttribute('data-ui') === 'resume' ? 'resume' : null;
          const fileLabel = uploadLabel && !/^attach$/i.test(uploadLabel.trim())
            ? uploadLabel.trim() : (fileUi || (el.type === 'file' && el.id
              ? el.id.replaceAll('_', ' ') : null));
          const fileSelector = fileUi ? 'input[type=file][data-ui="' + CSS.escape(fileUi) + '"]' : null;
          const labelledBy = el.getAttribute('aria-labelledby');
          const labelledText = labelledBy ? labelledBy.split(/\\s+/).map(id => document.getElementById(id)?.innerText || '').join(' ').trim() : '';
          const options = radios.length
            ? radios.map(r => r.labels?.[0]?.innerText.trim() || r.value)
            : (el.tagName === 'SELECT' ? Array.from(el.options).map(o => o.text.trim()).filter(Boolean) : []);
          const nameSelector = el.name ? (el.type === 'radio' ? 'input[type=radio]' : el.tagName.toLowerCase())
            + '[name="' + CSS.escape(el.name) + '"]' : null;
          const formSelector = el.form?.id ? '#' + CSS.escape(el.form.id) + ' ' : '';
          const adjacentLabel = !radios.length && preceding?.endsWith('✱') ? preceding : null;
          return {
            tag: el.tagName.toLowerCase(), type: el.tagName === 'INPUT' ? el.type : (el.getAttribute('type') || el.tagName.toLowerCase()),
            id, fileSelector, nameSelector: nameSelector ? formSelector + nameSelector : null, name: el.getAttribute('name'), placeholder: el.getAttribute('placeholder'),
            label: question || fileLabel || labels[0] || aria || labelledText || adjacentLabel || null,
            role: radios.length ? 'radio_group' : el.getAttribute('role'),
            required: Boolean((radios.length ? radios.some(r => r.required) : el.required)
              || el.getAttribute('aria-required') === 'true' || fileLabel?.endsWith('*') || adjacentLabel),
            options, testId: el.getAttribute('data-testid')
          };
        })"""
    )

    fields: list[FormField] = []
    for item in data:
        locators: list[LocatorCandidate] = []
        if item.get("fileSelector"):
            locators.append(LocatorCandidate(strategy="css", value=item["fileSelector"]))
        if item.get("id") and item.get("role") != "radio_group" and not item.get("fileSelector"):
            locators.append(LocatorCandidate(strategy="css", value=item["id"]))
        if item.get("nameSelector"):
            locators.append(LocatorCandidate(strategy="css", value=item["nameSelector"]))
        if item.get("label") and item["role"] not in {"radio_group", "checkbox_group"}:
            locators.append(LocatorCandidate(strategy="label", value=item["label"]))
        if item.get("testId"):
            locators.append(LocatorCandidate(strategy="test_id", value=item["testId"]))
        if item.get("placeholder"):
            locators.append(LocatorCandidate(strategy="placeholder", value=item["placeholder"]))
        fields.append(
            FormField(
                label=item.get("label"),
                name=item.get("name"),
                input_type=item.get("role") or item.get("type", "unknown"),
                required=item.get("required", False),
                options=item.get("options", []),
                locators=locators,
            )
        )

    return PageSnapshot(
        url=page.url,
        title=await page.title(),
        page_text=(await page.locator("body").inner_text())[:12000],
        fields=fields,
        captured_at=datetime.now(UTC).isoformat(),
    )
