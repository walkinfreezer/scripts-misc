# eBay UK deal notifier

Alerts your phone about new Buy It Now listings, and auctions ending soon, at 80% or less of the usual price.

## 1. Get eBay API keys (free)
1. Register at developer.ebay.com and create a **Production** keyset.
2. Complete eBay's “marketplace account deletion” step to activate it (apply for the exemption, as this app stores no user data).
3. Note the **App ID (Client ID)** and **Cert ID (Client Secret)**.

## 2. Set up alerts
Install the **ntfy** app and subscribe to a long, random topic name such as `deals-k3j9x2qp7m`. Anyone who knows the name can read it.

## 3. Run on your PC
Install Python, then make a file called `.env` in this folder:

    EBAY_APP_ID=your-app-id
    EBAY_CERT_ID=your-cert-id
    NTFY_TOPIC=your-topic

Then run (on Windows, use `py` if `python` doesn't work):

    python deal_finder.py --test
    python deal_finder.py --loop 10

## 4. Run on GitHub Actions
1. Create a **private** repo and upload these files.
2. If the upload skips the hidden folder, use **Add file → Create new file**, name it `.github/workflows/deals.yml` and paste the contents in.
3. In **Settings → Secrets and variables → Actions**, add `EBAY_APP_ID`, `EBAY_CERT_ID` and `NTFY_TOPIC`.
4. In the **Actions** tab, open “eBay deals” and press **Run workflow**.

It runs every 30 minutes, to stay within the free minutes for private repos. GitHub can start scheduled runs late.

Use either your PC or Actions at any one time, or you'll get duplicate alerts.

## How “usual price” works
eBay doesn't give ordinary developers sold prices. The app takes the median of current Buy It Now asking prices and multiplies it by `asking_to_sold` (0.9, an assumption). So by default an alert means roughly 72% of the median asking price or less.

For better accuracy, check real sold prices on eBay yourself and add `"avg_price": 210` to a search.

## Editing searches (`searches.json`)
- `q`: every word must appear in the title.
- `category`: eBay category ID, which keeps accessories out (optional).
- `min_price`: ignores cheaper Buy It Now listings and leaves them out of the median.
- `exclude`: words that rule a listing out.

At a 10-minute loop, keep to about 15 searches to stay within eBay's daily call limit.

An auction's price can rise sharply in its final minutes, so treat those alerts as ones to watch.
