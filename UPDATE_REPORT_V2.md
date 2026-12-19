# UPDATE REPORT V2 — Plans (days), Free Trial, Coins, Referral, Top-Up, Expiry

## नई / बदली फाइलें
- `panel_core.py` (नई) — coins, plan activation, trial, expiry, 24h reminder, referral, migration का शुद्ध लॉजिक (coupon_core जैसा)
- `main.py` — मौजूदा फाइल में ही बदलाव (UI/बटन/कमांड हटाए नहीं गए, सिर्फ जोड़े/ठीक किए गए)
- `Procfile`, `railway.json` — `python bot.py` → `python main.py` (bot.py फाइल है ही नहीं, deploy fail होता)
- `test_panel_core.py`, `test_panel_integration.py` (नए टेस्ट), `test_topup_static.py` (1 assertion नए तरीके के हिसाब से अपडेट)

## सबसे ज़रूरी बातें (पढ़ें)
1. **Coins सिस्टम पहले मौजूद ही नहीं था** — वॉलेट सिर्फ ₹ में था और प्लान खरीदने में इस्तेमाल नहीं होता था। अब `wallet` फील्ड ही Coins बैलेंस है (पुराना बैलेंस 1:1 कोइन बना, कुछ रीसेट नहीं हुआ)।
   Top-Up रेट Admin → Plans Editor → Coin Rate (डिफ़ॉल्ट ₹1 = 1 Coin)।
2. **Referral Reward का डिफ़ॉल्ट 20 Coins** है (वही जो एडमिन स्क्रीन पहले दिखाती थी, पर पहले कभी पे नहीं होता था)। नकली अकाउंट से फार्मिंग का खतरा है — Admin → Referral System → Reward Config में अपनी पसंद का मान रखें (0 भी चलेगा)।
3. **Free Trial अब Pro प्लान नहीं देता।** पहले 48h Pro (8 बॉट) मिलता था। अब अलग "trial" प्लान है: डिफ़ॉल्ट 2 दिन, 2 बॉट — Admin → Plans Editor → Free Trial से बदलें।
4. **Free प्लान (2 बॉट) पहले जैसा चालू है।** एक्सपायर के बाद बॉट अपने-आप रुकते हैं, पर यूजर Free की लिमिट (2) तक हाथ से फिर चला सकता है। इसे बंद करना हो तो Edit Details → Free → Max Bots = 0।
5. **सुरक्षा:** `main.py` में अब भी `BOT_TOKEN_HARDCODED = "...:AAF..."` (लगभग लाइन 542) मौजूद है, जबकि पुरानी रिपोर्ट में लिखा था कि हट गया। मैंने व्यवहार नहीं बदला (आपका deploy टूट सकता था)। कृपया BotFather से टोकन बदलें और सिर्फ `BOT_TOKEN` env में रखें।
6. **पुराना और नया प्लान जोड़ने का नियम:** वही प्लान दोबारा लें → दिन मौजूदा expiry के *बाद* जुड़ते हैं। दूसरा प्लान लें → नया प्लान अभी शुरू, पुराने प्लान के बचे दिन आगे नहीं जुड़ते (खरीद स्क्रीन पर यूजर को साफ लिखा दिखता है)।

## क्या ठीक/जोड़ा गया
**Plans (Days-based):** Admin → Settings → Plans Editor: ➕ Add Plan (नाम, ₹, Coins, दिन, बॉट), ✏️ Edit Details (नाम/₹/Coins/दिन/बॉट/RAM/विवरण/बिक्री-अंतिम-तारीख, Enable/Disable, Delete), पुराने ± बटन भी चालू। Delete: अगर यूजर एक्टिव हैं तो प्लान archive होता है (उनकी लिमिट बनी रहती है), वरना हट जाता है। पुराने `plan_price_*`/`plan_max_bots_*` बदलाव अपने-आप नए स्टोर में चले जाते हैं।
**Free Trial:** एडमिन दिन/बॉट-लिमिट/ON-OFF सेट करे; एक यूजर ID पर सिर्फ एक बार (record दोबारा बनने पर भी नहीं); शुरू/खत्म समय सेव; खत्म होने पर सूचना + बॉट स्टॉप, फाइलें सुरक्षित।
**Expiry:** अब एक ही इंजन (हर मिनट)। पहले 3 अलग-अलग कोड थे (एक बॉट रोके बिना ही डाउनग्रेड करता था, एक 7/3/1 दिन के रिमाइंडर भेजता था, Admin व्यू गलत फील्ड `plan_expiry` पढ़ते थे और हमेशा खाली दिखते थे)। अब: ठीक 24 घंटे पहले *एक* रिमाइंडर (प्लान नाम + IST तारीख), मार्कर डेटाबेस में सेव → रीस्टार्ट के बाद भी दोबारा नहीं; एक्सपायर पर बॉट रुकें (मैन्युअल-स्टॉप मोड में ताकि watchdog वापस न चला दे), फाइलें/डेटा/कॉन्फिग सुरक्षित; नया प्लान लेते ही रुके हुए बॉट नई लिमिट तक अपने-आप चालू। तारीखें UTC में सेव, यूजर को IST में दिखती हैं।
**हर बॉट स्टार्ट पर प्लान जाँच:** पहले कोई जाँच नहीं थी (एक्सपायर/लिमिट पार यूजर बॉट चला सकता था, बूट पर भी)। अब बटन, restart, watchdog और boot-restore सब एक ही gate से गुज़रते हैं (Owner/Admin छूट)।
**Wallet/Coins:** हर लेन-देन `coin_history` में; एक ही ID पर दोबारा credit/debit नामुमकिन; बैलेंस कभी माइनस नहीं; Wallet स्क्रीन पर बैलेंस, 📜 Coin History (Referral Coins सहित), 💳 Payment History; Admin: Users → Wallet में `uid +/-/=amount` और `view uid` (बैलेंस, referral, पूरी हिस्ट्री)।
**Coins से खरीद:** Plans → प्लान → Pay with Coins → कूपन (वही मौजूदा Coupon Engine) → Confirm। कूपन का % या fixed डिस्काउंट Coins पर उसी अनुपात में लगता है (₹100 प्लान, 20% → 100 Coins = 80 Coins)। कूपन claim, coins कटना और प्लान activation एक साथ; कुछ फेल हुआ तो कूपन वापस, coins नहीं कटते।
**Top-Up:** Approve पर Coins जमा (₹ × रेट), दोबारा Approve/status गड़बड़ होने पर भी डबल credit नहीं; Reject पर कुछ नहीं। मौजूदा QR/UPI/UTR/स्क्रीनशॉट फ्लो वैसा ही।
**Referral:** पहले लिंक से सिर्फ ref_count बढ़ता था, `referrals` सूची नहीं भरती थी (इसलिए Leaderboard/Admin आँकड़े खाली), और इनाम कभी वॉलेट में नहीं जाता था। अब रिकॉर्ड + Coins + bot slot (+1, पहले जैसा) एक ही बार; Admin ON/OFF टॉगल अब सच में काम करता है; `?start=123` और `?start=ref_123` दोनों चलते हैं; पुराने रेफरल बिना कोई Coin दिए सूची में जोड़े गए।
**पुराना UPI प्लान-पेमेंट:** मौजूदा फ्लो चालू; दूसरा पुराना `payment_requests` अप्रूवल हमेशा 30 दिन देता था — अब प्लान के दिन, एक ही बार।
**छोटे बग:** टूटा बटन `adm_private_group` (गायब फ़ंक्शन), Gift Plan में lifetime फ्लैग खो जाना, गिफ्ट के बाद देने वाले के बॉट चलते रहना, कूपन/डिस्एबल्ड/trial प्लान को crafted callback से खरीद पाना।
**डेटा सुरक्षा:** पहली बार चलने पर `panel_db.json.pre_v2_backup` बनती है; माइग्रेशन सिर्फ जोड़ने वाला है (यूजर/बॉट/पेमेंट कुछ डिलीट नहीं, कोई बैलेंस नहीं बदलता)।

## टेस्ट (सब Linux sandbox में चलाए)
- `test_panel_core.py` — 35 पास
- `test_panel_integration.py` — 37 पास (असली main.py, नकली Telegram बॉट, temp फोल्डर): प्लान खरीद, Free Trial पूरा चक्र, Plan Expiry, 24h Reminder (एक बार / रीस्टार्ट के बाद), Coin Deduction, Referral, Top-Up Approval, Coupon Discount/Expiry/Limits, Duplicate Payment Prevention, Bot Stop on Expiry (फाइलें बचीं), सभी नए बटन राउट
- पुराने टेस्ट: coupon core/migration (21) पास, coupon static (पास), top-up static (5 पास; 1 assertion नए idempotent credit के हिसाब से बदली)
- कुल `unittest discover`: 96 पास, 0 फेल

## जो टेस्ट नहीं हो सका / अधूरा
- असली Telegram से लाइव टेस्ट नहीं हुआ (टोकन/नेटवर्क नहीं) — बॉट/मैसेज नकली ऑब्जेक्ट से जाँचे। पहली बार deploy के बाद 1 टेस्ट प्लान, 1 Top-Up और 1 trial खुद चलाकर देखें।
- असली बॉट प्रोसेस का expiry-stop सिर्फ नकली प्रोसेस से टेस्ट हुआ (stop_child का पुराना कोड वही है)।
- `referral_min_plan` सेटिंग पहले भी लागू नहीं थी, अब भी नहीं।
- Plan Add/Edit केवल Owner के लिए (पहले जैसा); Coins एडजस्ट Admin भी कर सकते हैं (पहले जैसा)।
- कूपन claim (SQLite) और डेटाबेस (JSON) दो अलग स्टोर हैं; दोनों के बीच प्रोसेस क्रैश हो तो एक कूपन-उपयोग "खर्च" दिख सकता है (Coins सुरक्षित रहते हैं)।
- JSON डेटाबेस एक ही सर्वर के लिए है; एक से ज़्यादा सर्वर पर एक साथ न चलाएँ।
