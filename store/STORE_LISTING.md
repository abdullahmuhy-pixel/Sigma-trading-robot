# PipsTribe - app store kit

Everything needed to publish PipsTribe on **Google Play** and the **Apple App Store**.
Website: your PipsTribe address (now https://pipdesk.onrender.com, later your own domain) · Support: info.pipdesk@gmail.com
Publisher: Webpluse Insights

---

## 1. Listing text (same for both stores)

**App name:** PipsTribe - Trading Community
**Short description (Play, max 80):** Trading community with an AI analyst. Rooms, groups and graded trade ideas.
**Subtitle (Apple, max 30):** Trading community & AI analyst
**Keywords (Apple, max 100):** forex,trading,gold,crypto,community,chart,analysis,traders,ideas,pips,learn,XAUUSD

**Full description (max 4000):**

PipsTribe is where traders meet as a tribe. Talk markets in live rooms, start or join groups, share your analysis - and build a track record that's actually verified.

LIVE ROOMS & CHANNELS
• Lounges for every market (gold, EUR/USD, GBP/USD, JPY pairs, crypto) and every session (Asia, London, New York)
• Channels to share analysis, trade setups, wins, failed setups, selfies and voice notes
• Photos, chart screenshots and voice notes right in the chat

GROUPS, LIKE TELEGRAM
• Start a public or private group and choose its channels
• Admins post group trades that are paper-traded and graded automatically
• Public groups are ranked by win rate, so you know a group before you join

TRADE IDEAS, GRADED HONESTLY
• Post a trade idea - it's tracked against real market prices
• Live ideas can't be edited or deleted, the spread is included, and losses count too
• Climb the leaderboard and unlock badges like Hot hand, Sharpshooter and Trader of the month

SIGMA, YOUR AI ANALYST
• Ask about any chart or send a screenshot
• See both sides of the trade, three entry options, probabilities and the news that matters
• Sigma's market scan and alerts for forex majors, JPY pairs, gold, silver and crypto

PRACTISE SAFELY
• A demo account to practise without risking money

Free to join. Gold and Platinum plans add community areas, more posting and more AI analysis.

IMPORTANT: PipsTribe provides market analysis and education, not financial advice. Nothing in the app is a recommendation to buy or sell. Trading forex, metals, CFDs and crypto carries a high risk of losing money. PipsTribe does not execute trades or hold your money.

**Links:** Privacy policy `/privacy` · Terms `/terms` · Account deletion `/delete-account` · Support `info.pipdesk@gmail.com`

---

## 2. Google Play

**Cost:** US$25 once (Play Console developer account).
**Account type:** register as an **Organisation** (Webpluse Insights). You'll need a D-U-N-S number (free from Dun & Bradstreet, takes a few days). New *personal* accounts must run a closed test with 12+ testers for 14 days before going public - organisation accounts are exempt.

**Build the app (no computer needed - works from your tablet's browser):**
1. Go to **pwabuilder.com**, enter your PipsTribe web address, tap **Package for stores → Android**.
2. Options: Package ID `com.pipstribe.app` · App name `PipsTribe` · Launcher name `PipsTribe` · **Start URL `/?source=play`** · Theme & background colour `#0a0e14` · Signing key: **Create new**.
3. Download the zip. **Keep the signing key file and its passwords safe** - you need them for every update.
4. Play Console → Create app → upload the `.aab` to **Internal testing** first.
5. Play Console → **App integrity → App signing**: copy the **SHA-256 certificate fingerprint**. In Render → Environment add `ANDROID_SHA256` = that fingerprint (if PWABuilder showed a second one, add both, comma-separated). This removes the browser bar so PipsTribe opens full-screen.

**Store listing:** category **Finance** (or Social). Icon `play-icon-512.png`, feature graphic `feature-graphic-1024x500.png`, 2-8 phone screenshots (take them from the live app once the community has real activity).

**Financial features declaration:** "My app doesn't provide any financial features" - PipsTribe does not offer loans, payments, trading execution, crypto wallets or investment accounts.

**Content rating questionnaire:** Category *Social/Communication*. Users can interact and share content: **Yes**. User-generated content is moderated (report, block, moderators): **Yes**. No gambling, no violence. Expected rating: Teen/12+ (PipsTribe itself requires 18+ at sign-up).

**Data safety form:**
| Data | Collected | Shared | Why | Optional |
|---|---|---|---|---|
| Email address | Yes | No | Account | No |
| Name / username, profile photo | Yes | No | Account, app functionality | Photo optional |
| Photos, voice recordings (posted in chat) | Yes | No | App functionality | Yes |
| Messages & other user-generated content | Yes | No | App functionality | No |
| Purchase history (subscription status) | Yes | No | App functionality | Yes |
| App interactions (usage counts for plan limits) | Yes | No | App functionality, analytics | No |
| Device or other IDs (push notification token) | Yes | No | App functionality | Yes |
Data is encrypted in transit: **Yes**. Users can request deletion: **Yes** (in app + `/delete-account`). Data is not sold. Service providers (Supabase, Render, Anthropic, Paystack) count as processors, not "sharing".

**Billing:** Google requires Google Play Billing for in-app subscriptions. The Play version therefore opens with `?source=play`, which **hides prices and purchase buttons** - members on Android buy plans on the website. (Adding Play Billing later is possible.)

---

## 3. Apple App Store

**Cost:** US$99 per year (Apple Developer Program). Enrol as an **Organisation** (Webpluse Insights, D-U-N-S number needed).

**Build the app:** Apple only accepts apps built with Xcode on a Mac.
1. pwabuilder.com → **Package for stores → iOS** → Bundle ID `com.pipstribe.app` · **URL `/?source=appstore`** · name `PipsTribe`.
2. Build and upload with Xcode - options without owning a Mac: a cloud Mac (MacinCloud, about US$1/hour) or **Codemagic** (builds from the GitHub repo; free tier available).
3. App Store Connect → new app → upload the build through TestFlight first.

**App Review notes (paste in App Store Connect):**
> PipsTribe is a trading community and education app. It does not execute trades, hold funds or provide personalised financial advice; all analysis is general information with a risk disclaimer. User-generated content is moderated: members can report messages and block users, moderators can remove content and ban accounts, and all members accept the Community Guidelines at sign-up. Accounts can be deleted in Edit profile → Delete my account. No purchases are offered in the iOS app.
> Demo account: (create a reviewer account and put its email and password here)

**Age rating:** 17+ (unrestricted user-generated content, frequent/intense: none; simulated gambling: none). Category: **Finance** (primary), Social Networking (secondary).
**App Privacy labels:** same data as the Play table above - Contact Info (email), User Content (photos, audio, messages), Identifiers (user ID), Purchases, Usage Data; linked to the user; not used for tracking.
**Purchases:** Apple requires In-App Purchase for digital subscriptions sold in the app, so the iOS version (`?source=appstore`) shows **no prices, purchase buttons or links** to buy elsewhere. Members subscribe on the website.
**Screenshots:** 6.9" iPhone (1320×2868) and 13" iPad (2064×2752) if you support iPad.

**Know before you submit:** Apple sometimes rejects apps that are "a website in a wrapper" (guideline 4.2). PipsTribe has strong app-like features (push notifications, voice notes, offline screen, home-screen install) which helps; if Apple still asks for more native features, the next step is a native shell (Capacitor) around the same app.

---

## 4. Before you submit - checklist

- [ ] Domain bought and pointed at Render; set `PUBLIC_URL` in Render to it
- [ ] Render on a paid instance (the free one sleeps - store reviewers will see a 50-second blank start)
- [ ] Company details in Render: `COMPANY_REG_ZA`, `COMPANY_REG_NG`, `COMPANY_ADDRESS`, `INFO_OFFICER` (shown on the legal pages)
- [ ] Legal pages reviewed by a South African lawyer
- [ ] Supabase: leaked-password protection on; custom SMTP so emails come from PipsTribe
- [ ] A reviewer test account (Gold plan, granted from Plans → Owner tools)
- [ ] Community opened (Rooms → Open it) so reviewers can see it working
- [ ] Real screenshots taken from the live app
