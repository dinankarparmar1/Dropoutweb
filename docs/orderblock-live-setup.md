# Order Block Terminal — live setup (Kite + family view)

## Ek baar ka setup

### 1. Kite
1. https://developers.kite.trade → apni app → **Redirect URL** = `http://127.0.0.1`
2. Laptop par Python ho. Terminal: `pip install requests`
3. Repo ki branch `feature/orderblock-terminal` laptop par lao.
4. `python3 scripts/run_kite.py` chalao → `.env.kite` file banegi → `KITE_API_KEY` aur `KITE_API_SECRET` bharo.
   (`.env.kite` GitHub par kabhi nahi jaati. Chat mein paste mat karna.)

### 2. Firebase (website par family ke liye live, free)
1. https://console.firebase.google.com → **Add project** (Analytics off chalega).
2. **Build → Authentication → Get started**
   - Sign-in method: **Google** ON, **Email/Password** ON.
   - Users tab → **Add user**: ek "writer" email + strong password (laptop isse data bhejega).
   - Settings → **Authorized domains** → `dropouttraders.in` add karo.
3. **Build → Realtime Database → Create database** → location Singapore → **Locked mode**.
4. **Project settings → General → Your apps → Web (</>)** → app banao → `firebaseConfig` milega.
   Isme se `apiKey, authDomain, databaseURL, projectId, appId` chahiye.
   (Ye values public hoti hain — `orderblock.html` mein `CONFIG.firebase` mein jaati hain.)
5. `.env.kite` mein bharo:
   ```
   FIREBASE_API_KEY=...            (firebaseConfig.apiKey)
   FIREBASE_DB_URL=...             (firebaseConfig.databaseURL)
   FIREBASE_WRITER_EMAIL=...       (step 2 wala writer)
   FIREBASE_WRITER_PASSWORD=...
   FAMILY_EMAILS=aap@gmail.com,papa@gmail.com,bhai@gmail.com
   ```
6. `python3 scripts/run_kite.py --rules` → jo rules print hon, **Realtime Database → Rules** mein paste → **Publish**.
   Ab sirf in emails ko live data dikhega, writer hi likh sakta hai.

## Roz (9:10 AM, 1 minute)
1. `python3 scripts/run_kite.py`
2. Zerodha login page khulega → ID, password, TOTP.
3. "Site can't be reached" aaye to normal hai → address bar ka poora URL copy → terminal mein paste.
4. 2–3 minute → "LIVE" likha aayega. Window khuli rakho, laptop sleep off. 3:35 PM par khud band.

Family: dropouttraders.in/orderblock.html → **FAMILY LIVE LOGIN** / "Sign in with Google" → apne Google account se login.

## Problem?
- **403 / permission (Kite):** Kite Connect plan mein historical data access nahi — paid plan chahiye.
- **"NO LIVE ACCESS"** website par: email `FAMILY_EMAILS` mein nahi, ya rules publish nahi hue.
- **Firebase writer login failed:** `.env.kite` mein writer email/password check karo; Email/Password sign-in ON ho.
