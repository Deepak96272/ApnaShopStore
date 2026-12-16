# ApnaShopStore 🛍️

Flipkart-style shopping site — **ApnaShopStore** (India's Favorite Everyday Store).

## Stack
- **Backend:** Python + Flask (single file `api/index.py`)
- **Database:** MongoDB Atlas (products, users, orders, sessions, categories)
- **Photos:** Telegram Channel (product images served via `/tgimg` proxy)
- **Email OTP:** SMTP (Gmail App Password) — registration + COD order verification
- **Hosting:** Vercel serverless

## Features
- Product catalog with categories, search, wishlist, share
- Cart + quantity ±, ₹40 flat delivery, ETA = order date + 5 days
- Flipkart-style order timeline (Confirmed → Shipped → Out for delivery → Delivered)
- COD with **email OTP** verification; online payment slot (coming soon)
- Email-verified registration, server-side sessions (3 browsers / 30 days)
- Admin panel: products, categories (with delete → General), users, orders, settings
- PWA (installable), WhatsApp order integration

## Local run
```bash
pip install -r requirements.txt
export MONGODB_URI=... MONGODB_DB=harsh_electric
export ADMIN_EMAIL=... ADMIN_PASSWORD=... SECRET_KEY=...
export TELEGRAM_BOT_TOKEN=... TELEGRAM_CHANNEL_ID=... TELEGRAM_ADMIN_ID=...
export SMTP_HOST=smtp.gmail.com SMTP_PORT=587 SMTP_USER=... SMTP_PASS=... MAIL_FROM=...
python3 api/index.py   # http://localhost:8080
```

## Deploy
- Push to `main` → Vercel auto-deploys (project: **ApnaShopStore**)
- Vercel reads `vercel.json` → function `api/index.py`
