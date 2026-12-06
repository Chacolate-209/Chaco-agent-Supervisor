from __future__ import annotations

from .models import BrowserTask


def build_instruction(task: BrowserTask) -> str:
    custom = (task.instruction or "").strip()
    if custom:
        return custom

    if task.task_type == "search":
        query = task.query or ""
        return (
            f"Search the web for: {query}. "
            "Open relevant pages, summarize key findings, and provide source URLs."
        )

    if task.task_type == "extract_product":
        base = task.start_url or "an e-commerce website"
        hint = task.product_hint or task.query or "target product"
        return (
            f"Go to {base}. Find product information about {hint}. "
            "Extract title, current price, currency, stock status, product URL, and key specs. "
            "Return concise structured text with one product per line."
        )

    if task.task_type == "login":
        base = task.start_url or "the target website"
        username = task.login_username or ""
        password = task.login_password or ""
        return (
            f"Open {base}. Login with username '{username}' and password '{password}'. "
            "After login, verify success by identifying one account-specific element. "
            "If MFA/CAPTCHA is required, stop and report waiting_for_human."
        )

    if task.task_type == "fill_form":
        base = task.start_url or "the target form page"
        pairs = "; ".join([f"{k}={v}" for k, v in task.form_data.items()])
        return (
            f"Open {base}. Fill the form fields with: {pairs}. "
            "Submit only if all required fields are filled and no validation errors are visible. "
            "Report submission status and any blocking issue."
        )

    return "Open the target website, execute the requested browser task, and report result with evidence URLs."
