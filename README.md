# Partners Mortgage dashboard

Static dashboard for the Partners Mortgage PriceHubble campaigns. `index.html` reads the campaign dropdown from `campaigns.json` and the figures from `data/`.

## Setup

```bash
python3 -m pip install -r requirements.txt
```

Create `.env` in the repo root. It is gitignored.

```bash
PH_Username=your-pricehubble-username
PH_Password=your-pricehubble-password
CIND_API_Key=your-cindie-api-key
```

## Update a campaign

`update_campaign.py` logs into the PriceHubble dashboard, refreshes microsite views for the selected campaign, and pulls Cindie performance when that campaign has a Cindie id.

```bash
python3 update_campaign.py --campaign-id email-partners-pricehubble-12-7
```

The Cindie draft id also works:

```bash
python3 update_campaign.py --campaign-id draft-fc7b8f075b5f4799ac1aec3ff3c878b4
```

`--campain-id` is accepted as the same flag.

Example output:

```text
Fetching Cindie performance for draft-fc7b8f075b5f4799ac1aec3ff3c878b4
Cindie updated: 63 replies, 2004 delivered, activity through 2026-12-30T22:14:32.315312+00:00
Logging into the PriceHubble dashboard
Read leads page 1: 100 rows, 100 microsites
...
Views updated for Partners Mortgage PriceHubble 12/7: 2655 rows matched, 6 microsites missing, 11 views across 8 opened microsites
```

The 9/30 campaign has no Cindie id, so that run updates page views only:

```bash
python3 update_campaign.py --campaign-id reporting-partners-pricehubble-9-30
```

## campaigns.json

Each entry needs `campaign_id`, `campaign_name` for the dropdown, and `data_set`:

```json
[
  {
    "campaign_id": "reporting-partners-pricehubble-9-30",
    "campaign_name": "Partners Mortgage PriceHubble 9/30 list",
    "data_set": "data/leads.js"
  },
  {
    "campaign_id": "email-partners-pricehubble-12-7",
    "campaign_name": "Partners Mortgage PriceHubble 12/7",
    "data_set": "data/leads-12-7.js"
  }
]
```

## View the dashboard

```bash
python3 -m http.server 8765
```

Open http://127.0.0.1:8765/

The published dashboard is https://jdgrayph.github.io/partners-dashboard/
