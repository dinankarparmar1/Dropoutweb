# Order Block Terminal — live setup (Kite + Lightsail server + phone login)

Laptop ki zaroorat nahi. Server (AWS Lightsail) din bhar chalta hai, aap roz phone se Kite login karte ho.

## A. Firebase (ek baar, ~15 min)
1. https://console.firebase.google.com → **Add project**.
2. **Authentication → Get started** → Sign-in method: **Google** ON, **Email/Password** ON.
   - Users → **Add user**: writer email + strong password (server isse data bhejega).
   - Settings → **Authorized domains** → `dropouttraders.in` add.
3. **Realtime Database → Create** → Singapore → **Locked mode**.
4. **Project settings → Your apps → Web (</>)** → `firebaseConfig` copy.

## B. Kite app (ek baar)
https://developers.kite.trade → apni app → **Redirect URL** = `https://dropouttraders.in/kite-login.html`

## C. Website config (main karunga — mujhe bhejo)
`assets/js/ob-config.js` mein: firebaseConfig (apiKey, authDomain, databaseURL, projectId, appId),
aapka Gmail (`adminEmails`), aur Kite **API key** (`kiteApiKey`, public hoti hai — secret nahi).

## D. Lightsail server (ek baar, ~10 min)
1. https://lightsail.aws.amazon.com → **Create instance** → Region **Mumbai** → Linux → **Ubuntu 24.04** → plan $5 → Create.
2. Instance ke **Connect using SSH** (browser terminal) mein ye ek line paste karo:
   ```
   curl -fsSL https://raw.githubusercontent.com/dinankarparmar1/Dropoutweb/feature/orderblock-terminal/scripts/server_setup.sh | bash
   ```
3. Ye keys poochega (secret/password type karte waqt dikhenge nahi): Kite API key + secret,
   Firebase apiKey + databaseURL, writer email + password, aapka Gmail, family Gmails.
4. Aakhir mein **Firebase rules** print honge → Firebase → Realtime Database → **Rules** → paste → **Publish**.

## E. Roz subah (phone se, 30 sec)
1. `dropouttraders.in/kite-login.html` kholo (bookmark kar lo) → **Login to Kite**.
2. Zerodha ID, password, TOTP → wapas page par aaoge → "TOKEN BHEJ DIYA" → 2–3 min mein **LIVE ✅**.
3. 3:35 PM par server khud band. Agla din phir 8:50 se wait karega.

## Website par kaun kya dekhta hai
- **Public:** board live chalta dikhta hai, naam/price/% chhupe (anonymous `/preview` feed) → "Request Access".
- **Members (approved):** poora live data. Aap upar **REQUESTS** se approve/revoke karte ho.
- **Family:** har subah apne aap approved.

> Kite data sirf personal use ke liye hai. Licensed vendor (TrueData/GDF) lene tak sirf family approve karo.

## Problem?
- Server logs: Lightsail SSH → `journalctl -u orderblock -f`
- Code update: `bash ~/dropoutweb/scripts/server_setup.sh`
- Keys badalni hon: `nano ~/dropoutweb/.env.kite` phir `sudo systemctl restart orderblock`
- **403 / permission (Kite):** Kite Connect plan mein historical data nahi — paid plan chahiye.
- **"NO LIVE ACCESS"**: email approved nahi ya rules publish nahi hue.
