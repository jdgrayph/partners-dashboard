#!/usr/bin/env python3
"""Refresh one campaign's microsite views and Cindie performance figures.

Reads PH_Username, PH_Password, and CIND_API_Key from .env.
Looks the campaign up in campaigns.json, logs into the PriceHubble dashboard,
updates page views on that campaign's data set, and pulls Cindie performance.

Usage:
  python3 update_campaign.py --campaign-id email-partners-pricehubble-12-7
  python3 update_campaign.py --campaign-id draft-fc7b8f075b5f4799ac1aec3ff3c878b4
"""

from __future__ import annotations

import argparse
import csv
import json
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent
CAMPAIGNS_PATH = ROOT / "campaigns.json"
CAMPAIGN_JS = ROOT / "data" / "campaign.js"
ENV_PATH = ROOT / ".env"
LOGIN_URL = "https://dash.pricehubble.com/login"
LEADS_URL = "https://dash.pricehubble.com/leads?limit=100"
CINDIE_URL = (
    "https://api.cindie.ai/api/pos/cindie/integrations/partners-mortgage/"
    "campaigns/performance?campaign_id={campaign_id}"
)
KEEP_CAMPAIGN_FIELDS = (
    "campaign_id",
    "campaign_name",
    "channel",
    "subject",
    "test_email",
    "test_sent_at",
    "cindie_campaign_id",
    "cindie_campaign_name",
)


def load_env(path: Path) -> dict[str, str]:
    if not path.exists():
        raise SystemExit(f"Missing {path.name}")
    values: dict[str, str] = {}
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        values[key.strip()] = value.strip().strip('"').strip("'")
    missing = [key for key in ("PH_Username", "PH_Password", "CIND_API_Key") if not values.get(key)]
    if missing:
        raise SystemExit("Missing " + ", ".join(missing) + " in .env")
    return values


def load_js_assignment(path: Path, name: str) -> Any:
    text = path.read_text(encoding="utf-8")
    marker = name + " ="
    start = text.find(marker)
    if start < 0:
        marker = name + "="
        start = text.find(marker)
    if start < 0:
        raise SystemExit(f"{path} does not define {name}")
    payload = text[start + len(marker) :].lstrip()
    value, _end = json.JSONDecoder().raw_decode(payload)
    return value


def write_js_assignment(path: Path, name: str, value: Any, pretty: bool = False) -> None:
    if pretty:
        body = json.dumps(value, indent=2, ensure_ascii=False)
    else:
        body = json.dumps(value, ensure_ascii=False)
    path.write_text(f"{name} = {body};\n", encoding="utf-8")


def load_campaign_report() -> dict[str, Any]:
    return load_js_assignment(CAMPAIGN_JS, "window.CAMPAIGN")


def find_campaign(campaign_id: str) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    catalog = json.loads(CAMPAIGNS_PATH.read_text(encoding="utf-8"))
    if not isinstance(catalog, list):
        raise SystemExit("campaigns.json must be an array")
    report = load_campaign_report()
    stored = report.get("campaigns") or []

    listed = next((row for row in catalog if row.get("campaign_id") == campaign_id), None)
    record = next((row for row in stored if row.get("campaign_id") == campaign_id), None)
    if listed is None or record is None:
        record = next((row for row in stored if row.get("cindie_campaign_id") == campaign_id), None)
        if record is not None:
            listed = next((row for row in catalog if row.get("campaign_id") == record.get("campaign_id")), None)
    if listed is None or record is None:
        known = ", ".join(row.get("campaign_id", "") for row in catalog)
        raise SystemExit(f"Unknown campaign id {campaign_id}. Known ids: {known}")
    return listed, record, report


def cindie_campaign_id(record: dict[str, Any], requested: str) -> str | None:
    if record.get("cindie_campaign_id"):
        return str(record["cindie_campaign_id"])
    if requested.startswith("draft-"):
        return requested
    return None


def fetch_cindie(api_key: str, campaign_id: str) -> dict[str, Any]:
    url = CINDIE_URL.format(campaign_id=urllib.parse.quote(campaign_id))
    request = urllib.request.Request(
        url,
        headers={
            "Authorization": "Bearer " + api_key,
            "Accept": "application/json",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=90) as response:
            payload = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as error:
        raise SystemExit(f"Cindie request failed with HTTP {error.code}") from error
    except urllib.error.URLError as error:
        raise SystemExit(f"Cindie request failed: {error.reason}") from error
    if not isinstance(payload, dict):
        raise SystemExit("Cindie response was not a JSON object")
    return payload


def merge_cindie(record: dict[str, Any], payload: dict[str, Any]) -> dict[str, Any]:
    campaigns = payload.get("campaigns") or []
    if not campaigns:
        raise SystemExit("Cindie response did not include a campaign")
    incoming = dict(campaigns[0])
    merged = dict(record)
    preserved = {key: record[key] for key in KEEP_CAMPAIGN_FIELDS if key in record}
    merged.update(incoming)
    merged.update(preserved)
    merged["cindie_campaign_id"] = incoming.get("campaign_id") or record.get("cindie_campaign_id")
    merged["cindie_campaign_name"] = incoming.get("campaign_name") or record.get("cindie_campaign_name")
    if incoming.get("activity_through"):
        merged["activity_through"] = incoming["activity_through"]
    elif payload.get("activity_through"):
        merged["activity_through"] = payload["activity_through"]
    elif not merged.get("activity_through"):
        merged["activity_through"] = payload.get("generated_at")
    if payload.get("generated_at"):
        merged["generated_at"] = payload["generated_at"]
    return merged


def site_key(url: str | None) -> str:
    if not url:
        return ""
    text = url.strip()
    if "/pb/" in text:
        return text.split("/pb/", 1)[1].split("?", 1)[0].strip("/")
    return text.rstrip("/")


def dismiss_browser_warning(page: Any) -> None:
    button = page.locator("#ph-ds-browser-support__button")
    if button.count() and button.first.is_visible():
        button.first.click()
        page.wait_for_timeout(1000)


def login(page: Any, username: str, password: str) -> None:
    page.goto(LOGIN_URL, wait_until="domcontentloaded", timeout=60000)
    dismiss_browser_warning(page)
    page.wait_for_selector("input[name=username]", timeout=30000)
    page.fill("input[name=username]", username)
    page.fill("input[name=password]", password)
    page.get_by_role("button", name="Log in").click()
    page.wait_for_url(lambda url: "/login" not in url, timeout=45000)
    dismiss_browser_warning(page)


def open_leads_list(page: Any) -> None:
    page.goto(LEADS_URL, wait_until="domcontentloaded", timeout=60000)
    dismiss_browser_warning(page)
    page.wait_for_selector("text=contacts", timeout=45000)
    list_button = page.get_by_role("button", name="List")
    if list_button.count() and list_button.first.get_attribute("aria-pressed") != "true":
        list_button.first.click()
    page.wait_for_selector("tbody tr", timeout=45000)
    set_page_size(page, "100")
    wait_for_leads_table(page)


def page_size_label(page: Any) -> str:
    boxes = page.locator("[role=combobox]")
    for index in range(boxes.count()):
        label = (boxes.nth(index).inner_text() or "").strip()
        if label.isdigit():
            return label
    return ""


def set_page_size(page: Any, size: str) -> None:
    if page_size_label(page) == size:
        return
    boxes = page.locator("[role=combobox]")
    for index in range(boxes.count()):
        label = (boxes.nth(index).inner_text() or "").strip()
        if not label.isdigit():
            continue
        boxes.nth(index).click()
        option = page.get_by_role("option", name=size)
        if option.count():
            option.first.click()
        else:
            page.get_by_text(size, exact=True).last.click()
        page.wait_for_function(
            """wanted => {
              const boxes = [...document.querySelectorAll('[role=combobox]')];
              return boxes.some(box => (box.innerText || '').trim() === wanted);
            }""",
            arg=size,
            timeout=15000,
        )
        page.wait_for_selector("tbody tr", timeout=30000)
        return


def wait_for_leads_table(page: Any, previous_first: str | None = None) -> None:
    page.wait_for_function(
        """previous => {
          const rows = [...document.querySelectorAll('tbody tr')];
          if (!rows.length) return false;
          const first = rows[0].innerText || '';
          if (!first.trim()) return false;
          if (previous && first === previous) return false;
          const next = [...document.querySelectorAll('button')].find(button => (button.innerText || '').trim() === 'Next');
          const sizeLabel = [...document.querySelectorAll('[role=combobox]')]
            .map(box => (box.innerText || '').trim())
            .find(label => /^\\d+$/.test(label));
          const size = Number(sizeLabel || rows.length);
          if (next && !next.disabled && rows.length < size) return false;
          return true;
        }""",
        arg=previous_first,
        timeout=30000,
    )


def read_visible_rows(page: Any) -> list[dict[str, Any]]:
    return page.evaluate(
        """() => [...document.querySelectorAll('tbody tr')].map(tr => {
          const cells = [...tr.querySelectorAll('td')].map(td => td.innerText.trim());
          const link = [...tr.querySelectorAll('a')].map(a => a.href).find(href => href.includes('/pb/')) || '';
          const views = Number.parseInt(cells[6] || '0', 10);
          return {
            site: link,
            views: Number.isFinite(views) ? views : 0,
            lastAccess: cells[7] || '-'
          };
        })"""
    )


def scrape_views(username: str, password: str) -> dict[str, dict[str, Any]]:
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as error:
        raise SystemExit("Install Playwright first: python3 -m pip install playwright") from error

    found: dict[str, dict[str, Any]] = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1400, "height": 900})
        try:
            login(page, username, password)
            open_leads_list(page)
            seen_pages = 0
            while True:
                if page_size_label(page) != "100":
                    set_page_size(page, "100")
                rows = read_visible_rows(page)
                if not rows:
                    raise SystemExit("The leads page did not show any rows")
                for row in rows:
                    key = site_key(row.get("site"))
                    if key:
                        found[key] = row
                seen_pages += 1
                print(f"Read leads page {seen_pages}: {len(rows)} rows, {len(found)} microsites", flush=True)
                next_button = page.get_by_role("button", name="Next")
                if not next_button.count() or next_button.first.is_disabled():
                    break
                first_row = page.locator("tbody tr").first.inner_text()
                next_button.first.click()
                wait_for_leads_table(page, first_row)
                if seen_pages > 400:
                    raise SystemExit("Stopped after 400 leads pages")
        finally:
            browser.close()
    return found


def load_data_set(data_set: str) -> tuple[Path, str, list[dict[str, Any]], dict[str, Any] | None]:
    path = ROOT / data_set
    if not path.exists():
        raise SystemExit(f"Missing data set {data_set}")
    text = path.read_text(encoding="utf-8")
    meta = None
    if "window.LEADS_12_7" in text:
        meta = load_js_assignment(path, "window.LEADS_12_7_META")
        rows = load_js_assignment(path, "window.LEADS_12_7")
        return path, "window.LEADS_12_7", rows, meta
    rows = load_js_assignment(path, "window.LEADS")
    return path, "window.LEADS", rows, meta


def write_data_set(path: Path, variable: str, rows: list[dict[str, Any]], meta: dict[str, Any] | None) -> None:
    if variable == "window.LEADS_12_7":
        meta_text = json.dumps(meta or {}, ensure_ascii=False)
        rows_text = json.dumps(rows, ensure_ascii=False)
        path.write_text(
            f"window.LEADS_12_7_META = {meta_text};\nwindow.LEADS_12_7 = {rows_text};\n",
            encoding="utf-8",
        )
        return
    write_js_assignment(path, variable, rows)


def update_csv(rows: list[dict[str, Any]]) -> None:
    csv_path = ROOT / "data" / "leads.csv"
    if not csv_path.exists():
        return
    by_site = {site_key(row.get("site")): row for row in rows if row.get("site")}
    with csv_path.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        fieldnames = reader.fieldnames or []
        csv_rows = list(reader)
    for csv_row in csv_rows:
        match = by_site.get(site_key(csv_row.get("Site")))
        if not match:
            continue
        csv_row["PageViews"] = str(match.get("views", 0))
        csv_row["LastAccess"] = match.get("lastAccess") or "-"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=fieldnames, lineterminator="\r\n")
        writer.writeheader()
        writer.writerows(csv_rows)


def apply_views(rows: list[dict[str, Any]], scraped: dict[str, dict[str, Any]], email_list: bool) -> dict[str, int]:
    updated = 0
    missing = 0
    unread = 0
    for row in rows:
        key = site_key(row.get("site"))
        if not key:
            if email_list:
                row["viewsRead"] = False
            continue
        hit = scraped.get(key)
        if hit is None:
            missing += 1
            if email_list:
                row["viewsRead"] = False
                unread += 1
            continue
        row["views"] = hit["views"]
        if email_list:
            row["viewedAt"] = hit["lastAccess"] if hit["views"] else (row.get("viewedAt") or "-")
            if not hit["views"]:
                row["viewedAt"] = "-"
            row["viewsRead"] = True
        else:
            row["lastAccess"] = hit["lastAccess"] if hit["views"] else "-"
        updated += 1
    return {"updated": updated, "missing": missing, "unread": unread}


def unique_view_total(rows: list[dict[str, Any]]) -> tuple[int, int]:
    seen: dict[str, int] = {}
    for row in rows:
        key = site_key(row.get("site"))
        if not key or key in seen:
            continue
        seen[key] = int(row.get("views") or 0)
    opened = sum(1 for views in seen.values() if views > 0)
    return sum(seen.values()), opened


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Update one campaign from PriceHubble and Cindie.")
    parser.add_argument("--campaign-id", "--campain-id", dest="campaign_id", required=True)
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    env = load_env(ENV_PATH)
    listed, record, report = find_campaign(args.campaign_id)
    data_path, variable, rows, meta = load_data_set(listed["data_set"])
    email_list = variable == "window.LEADS_12_7"

    cindie_id = cindie_campaign_id(record, args.campaign_id)
    if cindie_id:
        print(f"Fetching Cindie performance for {cindie_id}", flush=True)
        payload = fetch_cindie(env["CIND_API_Key"], cindie_id)
        merged = merge_cindie(record, payload)
        for index, campaign in enumerate(report["campaigns"]):
            if campaign.get("campaign_id") == record.get("campaign_id"):
                report["campaigns"][index] = merged
                break
        write_js_assignment(CAMPAIGN_JS, "window.CAMPAIGN", report, pretty=True)
        print(
            "Cindie updated: "
            f"{merged.get('leads_replied')} replies, "
            f"{merged.get('messages_delivered')} delivered, "
            f"activity through {merged.get('activity_through')}",
            flush=True,
        )
    else:
        print("No Cindie campaign id on this campaign; skipped the performance request", flush=True)

    print("Logging into the PriceHubble dashboard", flush=True)
    scraped = scrape_views(env["PH_Username"], env["PH_Password"])
    counts = apply_views(rows, scraped, email_list)
    if meta is not None:
        meta["views_read_at"] = datetime.now().strftime("%Y-%m-%dT%H:%M:%S")
    write_data_set(data_path, variable, rows, meta)
    if not email_list:
        update_csv(rows)
    views, opened = unique_view_total(rows)
    print(
        f"Views updated for {listed['campaign_name']}: "
        f"{counts['updated']} rows matched, {counts['missing']} microsites missing, "
        f"{views} views across {opened} opened microsites",
        flush=True,
    )


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
