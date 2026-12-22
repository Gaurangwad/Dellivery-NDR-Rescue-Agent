"""Reviewed reply templates in en / hi / hinglish / ta / tanglish.

Readbacks, confirmations and anything that states a fact (date, slot, address, amount, link)
always come from here, never from the LLM. Templates contain no promises: no refunds,
discounts, free delivery or compensation (tests/test_templates.py checks every string).
"""

from __future__ import annotations

import datetime as dt
from typing import Any

T: dict[str, dict[str, str]] = {
    # ------------------------------------------------------------------ openings
    "open_unreachable": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). "
        "Our courier couldn't reach you today. When should we come again? We can deliver {days}, in the "
        "morning, afternoon or evening.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। "
        "हमारा कूरियर आज आपसे संपर्क नहीं कर पाया। हम दोबारा कब आएँ? हम {days} आ सकते हैं — सुबह, दोपहर या शाम।",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Hamara courier aaj aapse contact nahi kar paaya. Hum dobara kab aayein? Hum {days} aa sakte hain "
        "— subah, dopahar ya shaam.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "இன்று எங்கள் கூரியர் உங்களைத் தொடர்பு கொள்ள முடியவில்லை. மீண்டும் எப்போது வரலாம்? {days} வரலாம் — "
        "காலை, மதியம் அல்லது மாலை.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Innaiku engal courier ungala contact panna mudiyala. Thirumba eppo varalam? {days} varalam — "
        "kaalai, madhiyam illana maalai.",
    },
    "open_future": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). "
        "You asked us to come later. Which day and time suit you? We can deliver {days}, in the morning, "
        "afternoon or evening.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। "
        "आपने बाद में आने को कहा था। कौन सा दिन और समय ठीक रहेगा? हम {days} आ सकते हैं — सुबह, दोपहर या शाम।",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Aapne baad mein aane ko kaha tha. Kaunsa din aur time theek rahega? Hum {days} aa sakte hain — "
        "subah, dopahar ya shaam.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "பிறகு வரச் சொன்னீர்கள். எந்த நாள், எந்த நேரம் வசதி? {days} வரலாம் — காலை, மதியம் அல்லது மாலை.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Apram vara sonneenga. Endha naal, endha time convenient? {days} varalam — kaalai, madhiyam "
        "illana maalai.",
    },
    "open_address": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). "
        "Our courier couldn't find your address{why}. Please send your full address: house/flat number "
        "and street, a nearby landmark, and the 6-digit pincode.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। "
        "हमारा कूरियर आपका पता नहीं ढूँढ पाया{why}। कृपया पूरा पता भेजें: मकान/फ़्लैट नंबर और गली, पास का कोई "
        "लैंडमार्क, और 6 अंकों का पिनकोड।",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Hamara courier aapka address nahi dhoondh paaya{why}. Please poora address bhejiye: ghar/flat "
        "number aur gali, paas ka koi landmark, aur 6 digit ka pincode.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "எங்கள் கூரியரால் உங்கள் முகவரியைக் கண்டுபிடிக்க முடியவில்லை{why}. முழு முகவரியை அனுப்புங்கள்: "
        "வீடு/பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம் (landmark), 6 இலக்க பின்கோடு.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Engal courier-ku unga address kandupidikka mudiyala{why}. Full address anuppunga: veedu/flat "
        "number, street, pakkathula oru landmark, 6 digit pincode.",
    },
    "open_cod": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). "
        "The delivery couldn't be completed because the cash wasn't ready. {cod_options}",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। "
        "कैश तैयार न होने की वजह से डिलीवरी नहीं हो पाई। {cod_options}",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Cash ready na hone ki wajah se delivery nahi ho paayi. {cod_options}",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "பணம் தயாராக இல்லாததால் டெலிவரி முடியவில்லை. {cod_options}",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Cash ready illadhadhala delivery mudiyala. {cod_options}",
    },
    "open_refused": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). "
        "Our courier says the parcel was refused at the door. Would you still like it? If not, we'll "
        "return it to {brand}.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। "
        "कूरियर के अनुसार पार्सल लेने से मना किया गया। क्या आपको अब भी यह चाहिए? अगर नहीं, तो हम इसे {brand} को "
        "वापस भेज देंगे।",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Courier ke hisaab se parcel lene se mana kiya gaya. Kya aapko ab bhi yeh chahiye? Agar nahi, "
        "toh hum ise {brand} ko wapas bhej denge.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "பார்சலை வாங்க மறுத்ததாக கூரியர் சொல்கிறார். இன்னும் இது வேண்டுமா? வேண்டாம் என்றால் {brand}-க்கு "
        "திருப்பி அனுப்புவோம்.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Parcel vaanga marutheenga-nu courier solraru. Innum idhu venuma? Vendam-na {brand}-ku thiruppi "
        "anuppuvom.",
    },
    "open_not_ordered": {
        "en": "Hi {name}, this is Dellivery about a {brand} order for {item} ({amount} cash on delivery) placed "
        "in your name. Our courier was told it wasn't ordered. Would you like us to deliver it? If not, "
        "we'll return it to {brand}.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपके नाम पर {brand} का {item} का ऑर्डर ({amount} कैश ऑन "
        "डिलीवरी)। कूरियर को बताया गया कि यह ऑर्डर नहीं किया गया। क्या हम इसे डिलीवर करें? अगर नहीं, तो हम इसे "
        "{brand} को वापस भेज देंगे।",
        "hinglish": "Namaste {name}, Dellivery se message — aapke naam par {brand} ka {item} ka order ({amount} cash "
        "on delivery). Courier ko bataya gaya ki yeh order nahi kiya gaya. Kya hum ise deliver karein? "
        "Agar nahi, toh hum ise {brand} ko wapas bhej denge.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் பெயரில் {brand} {item} ஆர்டர் ({amount} கேஷ் ஆன் "
        "டெலிவரி). இதை ஆர்டர் செய்யவில்லை என்று கூரியரிடம் சொல்லப்பட்டது. நாங்கள் டெலிவரி செய்யலாமா? "
        "வேண்டாம் என்றால் {brand}-க்கு திருப்பி அனுப்புவோம்.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga per-la {brand} {item} order ({amount} cash on "
        "delivery). Idha order pannala-nu courier-kitta sonnanga. Naanga deliver pannalama? Vendam-na "
        "{brand}-ku thiruppi anuppuvom.",
    },
    "open_refused_or_not_ordered": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). We "
        "couldn't deliver it. Would you still like it? If not, we'll return it to {brand}.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। हम "
        "इसे डिलीवर नहीं कर पाए। क्या आपको अब भी यह चाहिए? अगर नहीं, तो हम इसे {brand} को वापस भेज देंगे।",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Hum ise deliver nahi kar paaye. Kya aapko ab bhi yeh chahiye? Agar nahi, toh hum ise {brand} "
        "ko wapas bhej denge.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "இதை டெலிவரி செய்ய முடியவில்லை. இன்னும் இது வேண்டுமா? வேண்டாம் என்றால் {brand}-க்கு திருப்பி "
        "அனுப்புவோம்.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Idha deliver panna mudiyala. Innum idhu venuma? Vendam-na {brand}-ku thiruppi anuppuvom.",
    },
    "open_generic": {
        "en": "Hi {name}, this is Dellivery about your {brand} order ({item}, {amount} cash on delivery). We "
        "couldn't deliver it today. When should we come again? We can deliver {days}, in the morning, "
        "afternoon or evening.",
        "hi": "नमस्ते {name}, Dellivery की ओर से संदेश — आपका {brand} ऑर्डर ({item}, {amount} कैश ऑन डिलीवरी)। आज "
        "डिलीवरी नहीं हो पाई। हम दोबारा कब आएँ? हम {days} आ सकते हैं — सुबह, दोपहर या शाम।",
        "hinglish": "Namaste {name}, Dellivery se message — aapka {brand} order ({item}, {amount} cash on delivery). "
        "Aaj delivery nahi ho paayi. Hum dobara kab aayein? Hum {days} aa sakte hain — subah, dopahar "
        "ya shaam.",
        "ta": "வணக்கம் {name}, Dellivery-யிலிருந்து — உங்கள் {brand} ஆர்டர் ({item}, {amount} கேஷ் ஆன் டெலிவரி). "
        "இன்று டெலிவரி செய்ய முடியவில்லை. மீண்டும் எப்போது வரலாம்? {days} வரலாம் — காலை, மதியம் அல்லது மாலை.",
        "tanglish": "Vanakkam {name}, Dellivery-la irundhu — unga {brand} order ({item}, {amount} cash on delivery). "
        "Innaiku deliver panna mudiyala. Thirumba eppo varalam? {days} varalam — kaalai, madhiyam "
        "illana maalai.",
    },
    # ------------------------------------------------------------------ fragments
    "why_house": {
        "en": " (the house number is missing)",
        "hi": " (मकान नंबर नहीं था)",
        "hinglish": " (ghar ka number missing tha)",
        "ta": " (வீட்டு எண் இல்லை)",
        "tanglish": " (veedu number illa)",
    },
    "why_landmark": {
        "en": " (it needs a landmark)",
        "hi": " (लैंडमार्क चाहिए)",
        "hinglish": " (landmark chahiye)",
        "ta": " (அடையாளம் தேவை)",
        "tanglish": " (landmark venum)",
    },
    "why_pincode": {
        "en": " (the pincode didn't match)",
        "hi": " (पिनकोड मेल नहीं खाया)",
        "hinglish": " (pincode match nahi hua)",
        "ta": " (பின்கோடு பொருந்தவில்லை)",
        "tanglish": " (pincode match aagala)",
    },
    "cod_options": {
        "en": "You can pay online instead (we'll send a secure payment link), or we can come again on a day when "
        "you have {amount} ready ({days}). Which do you prefer?",
        "hi": "आप ऑनलाइन भुगतान कर सकते हैं (हम सुरक्षित पेमेंट लिंक भेजेंगे), या हम उस दिन दोबारा आ सकते हैं जब {amount} "
        "तैयार हो ({days})। आप क्या चाहेंगे?",
        "hinglish": "Aap online pay kar sakte hain (hum secure payment link bhejenge), ya hum us din dobara aa sakte "
        "hain jab {amount} ready ho ({days}). Aap kya chahenge?",
        "ta": "ஆன்லைனில் செலுத்தலாம் (பாதுகாப்பான பேமெண்ட் லிங்க் அனுப்புவோம்), அல்லது {amount} தயாராக இருக்கும் "
        "நாளில் மீண்டும் வரலாம் ({days}). எது வசதி?",
        "tanglish": "Online-la pay pannalam (secure payment link anuppuvom), illana {amount} ready-a irukkura naal "
        "thirumba varalam ({days}). Edhu convenient?",
    },
    "cod_options_noprepaid": {
        "en": "We can come again on a day when you have {amount} ready. Which day suits you ({days})?",
        "hi": "हम उस दिन दोबारा आ सकते हैं जब {amount} तैयार हो। कौन सा दिन ठीक रहेगा ({days})?",
        "hinglish": "Hum us din dobara aa sakte hain jab {amount} ready ho. Kaunsa din theek rahega ({days})?",
        "ta": "{amount} தயாராக இருக்கும் நாளில் மீண்டும் வரலாம். எந்த நாள் வசதி ({days})?",
        "tanglish": "{amount} ready-a irukkura naal thirumba varalam. Endha naal convenient ({days})?",
    },
    # ------------------------------------------------------------------ asks
    "ask_date_slot": {
        "en": "Which day and time suit you? We can deliver {days}, in the morning, afternoon or evening.",
        "hi": "कौन सा दिन और समय ठीक रहेगा? हम {days} आ सकते हैं — सुबह, दोपहर या शाम।",
        "hinglish": "Kaunsa din aur time theek rahega? Hum {days} aa sakte hain — subah, dopahar ya shaam.",
        "ta": "எந்த நாள், எந்த நேரம் வசதி? {days} வரலாம் — காலை, மதியம் அல்லது மாலை.",
        "tanglish": "Endha naal, endha time convenient? {days} varalam — kaalai, madhiyam illana maalai.",
    },
    "ask_slot": {
        "en": "What time on {date}: morning, afternoon or evening?",
        "hi": "{date} को किस समय: सुबह, दोपहर या शाम?",
        "hinglish": "{date} ko kis time: subah, dopahar ya shaam?",
        "ta": "{date} அன்று எந்த நேரம்: காலை, மதியம் அல்லது மாலை?",
        "tanglish": "{date} endha time: kaalai, madhiyam illana maalai?",
    },
    "ask_slot_limited": {
        "en": "What time on {date}? We can come in the {slots}.",
        "hi": "{date} को किस समय? हम {slots} में आ सकते हैं।",
        "hinglish": "{date} ko kis time? Hum {slots} mein aa sakte hain.",
        "ta": "{date} அன்று எந்த நேரம்? {slots} வரலாம்.",
        "tanglish": "{date} endha time? {slots} varalam.",
    },
    "date_sunday": {
        "en": "Sorry, we don't deliver on Sundays. Can we come {days}?",
        "hi": "माफ़ कीजिए, रविवार को डिलीवरी नहीं होती। क्या हम {days} आ सकते हैं?",
        "hinglish": "Sorry, Sunday ko delivery nahi hoti. Kya hum {days} aa sakte hain?",
        "ta": "மன்னிக்கவும், ஞாயிற்றுக்கிழமை டெலிவரி இல்லை. {days} வரலாமா?",
        "tanglish": "Sorry, Sunday delivery illa. {days} varalama?",
    },
    "date_too_far": {
        "en": "We can only book a delivery up to {last}. Which of these works: {days}?",
        "hi": "हम {last} तक ही डिलीवरी बुक कर सकते हैं। इनमें से कौन सा दिन ठीक है: {days}?",
        "hinglish": "Hum {last} tak hi delivery book kar sakte hain. Inmein se kaunsa din theek hai: {days}?",
        "ta": "{last} வரை மட்டுமே டெலிவரி புக் செய்ய முடியும். இவற்றில் எது வசதி: {days}?",
        "tanglish": "{last} varaikkum dhaan delivery book panna mudiyum. Idhula edhu convenient: {days}?",
    },
    "date_past": {
        "en": "That time has already passed. We can deliver {days}. Which suits you?",
        "hi": "वह समय निकल चुका है। हम {days} आ सकते हैं। कौन सा ठीक रहेगा?",
        "hinglish": "Woh time nikal chuka hai. Hum {days} aa sakte hain. Kaunsa theek rahega?",
        "ta": "அந்த நேரம் கடந்துவிட்டது. {days} வரலாம். எது வசதி?",
        "tanglish": "Andha time poyiduchu. {days} varalam. Edhu convenient?",
    },
    "slot_not_offered": {
        "en": "Sorry, the {slot} slot isn't available for this delivery. We can come in the {slots}.",
        "hi": "माफ़ कीजिए, इस डिलीवरी के लिए {slot} का समय उपलब्ध नहीं है। हम {slots} में आ सकते हैं।",
        "hinglish": "Sorry, is delivery ke liye {slot} ka time available nahi hai. Hum {slots} mein aa sakte hain.",
        "ta": "மன்னிக்கவும், இந்த டெலிவரிக்கு {slot} நேரம் இல்லை. {slots} வரலாம்.",
        "tanglish": "Sorry, indha delivery-ku {slot} time illa. {slots} varalam.",
    },
    "ask_address_full": {
        "en": "Please send your full address: house/flat number and street, a nearby landmark, and the 6-digit pincode.",
        "hi": "कृपया पूरा पता भेजें: मकान/फ़्लैट नंबर और गली, पास का कोई लैंडमार्क, और 6 अंकों का पिनकोड।",
        "hinglish": "Please poora address bhejiye: ghar/flat number aur gali, paas ka koi landmark, aur 6 digit ka pincode.",
        "ta": "முழு முகவரியை அனுப்புங்கள்: வீடு/பிளாட் எண் மற்றும் தெரு, அருகிலுள்ள அடையாளம் (landmark), 6 இலக்க பின்கோடு.",
        "tanglish": "Full address anuppunga: veedu/flat number, street, pakkathula oru landmark, 6 digit pincode.",
    },
    "ask_line1": {
        "en": "Thanks. Please also send your house/flat number and street.",
        "hi": "धन्यवाद। कृपया मकान/फ़्लैट नंबर और गली भी भेजें।",
        "hinglish": "Thanks. Please ghar/flat number aur gali bhi bhejiye.",
        "ta": "நன்றி. வீடு/பிளாட் எண் மற்றும் தெருவையும் அனுப்புங்கள்.",
        "tanglish": "Nandri. Veedu/flat number, street-um anuppunga.",
    },
    "ask_landmark": {
        "en": "Is there a landmark near your place (a shop, school or temple)? It helps the courier find you. Reply 'no' to skip.",
        "hi": "क्या आपके घर के पास कोई लैंडमार्क है (दुकान, स्कूल या मंदिर)? इससे कूरियर को आसानी होगी। छोड़ने के लिए 'नहीं' लिखें।",
        "hinglish": "Kya aapke ghar ke paas koi landmark hai (dukaan, school ya mandir)? Isse courier ko aasani hogi. Skip karne ke liye 'nahi' likhiye.",
        "ta": "உங்கள் வீட்டருகே ஏதாவது அடையாளம் (கடை, பள்ளி, கோயில்) உள்ளதா? கூரியருக்கு உதவும். வேண்டாம் என்றால் 'இல்லை' என்று அனுப்புங்கள்.",
        "tanglish": "Unga veetu pakkathula edhavadhu landmark (kadai, school, kovil) irukka? Courier-ku help aagum. Skip panna 'illa'-nu anuppunga.",
    },
    "ask_pincode": {
        "en": "Thanks. Please send the 6-digit pincode too.",
        "hi": "धन्यवाद। कृपया 6 अंकों का पिनकोड भी भेजें।",
        "hinglish": "Thanks. Please 6 digit ka pincode bhi bhejiye.",
        "ta": "நன்றி. 6 இலக்க பின்கோடையும் அனுப்புங்கள்.",
        "tanglish": "Nandri. 6 digit pincode-um anuppunga.",
    },
    "bad_pincode": {
        "en": "{bad_pin} doesn't look like a valid pincode: it should have 6 digits. Could you send the correct pincode?",
        "hi": "{bad_pin} सही पिनकोड नहीं लगता: पिनकोड में 6 अंक होते हैं। कृपया सही पिनकोड भेजें।",
        "hinglish": "{bad_pin} sahi pincode nahi lagta: pincode mein 6 digit hote hain. Please sahi pincode bhejiye.",
        "ta": "{bad_pin} சரியான பின்கோடு இல்லை: பின்கோடில் 6 இலக்கங்கள் இருக்க வேண்டும். சரியான பின்கோடை அனுப்புங்கள்.",
        "tanglish": "{bad_pin} sariyana pincode illa: pincode-la 6 digit irukkanum. Sariyana pincode anuppunga.",
    },
    "not_serviceable": {
        "en": "Sorry, we don't deliver to pincode {pincode}. Could you check the pincode, or share another address we can deliver to?",
        "hi": "माफ़ कीजिए, हम पिनकोड {pincode} पर डिलीवरी नहीं करते। कृपया पिनकोड जाँच लें या कोई दूसरा पता भेजें।",
        "hinglish": "Sorry, hum pincode {pincode} par delivery nahi karte. Please pincode check kijiye ya koi doosra address bhejiye.",
        "ta": "மன்னிக்கவும், பின்கோடு {pincode}-க்கு டெலிவரி இல்லை. பின்கோடைச் சரிபார்க்கவும் அல்லது வேறு முகவரியை அனுப்பவும்.",
        "tanglish": "Sorry, pincode {pincode}-ku delivery illa. Pincode check pannunga illana vera address anuppunga.",
    },
    "ask_still_want": {
        "en": "Would you still like the parcel? Reply yes and tell me a day ({days}), or no and we'll return it to {brand}.",
        "hi": "क्या आपको अब भी पार्सल चाहिए? हाँ कहें और दिन बताएँ ({days}), या नहीं कहें तो हम इसे {brand} को वापस भेज देंगे।",
        "hinglish": "Kya aapko ab bhi parcel chahiye? Haan boliye aur din bataiye ({days}), ya nahi boliye toh hum ise {brand} ko wapas bhej denge.",
        "ta": "இன்னும் பார்சல் வேண்டுமா? ஆம் என்று சொல்லி நாளைச் சொல்லுங்கள் ({days}), இல்லை என்றால் {brand}-க்கு திருப்பி அனுப்புவோம்.",
        "tanglish": "Innum parcel venuma? Aama-nu sollitu naal sollunga ({days}), illa-na {brand}-ku thiruppi anuppuvom.",
    },
    "ask_change": {
        "en": "Sure, what should I change?",
        "hi": "ज़रूर, क्या बदलना है?",
        "hinglish": "Zaroor, kya badalna hai?",
        "ta": "சரி, எதை மாற்ற வேண்டும்?",
        "tanglish": "Sari, edha maathanum?",
    },
    # ------------------------------------------------------------------ readbacks
    "readback_reattempt": {
        "en": "Just to confirm: we'll deliver your {brand} order on {date}, in the {slot}. Shall I book it?",
        "hi": "पुष्टि कर दें: हम आपका {brand} ऑर्डर {date} को {slot} में डिलीवर करेंगे। बुक कर दें?",
        "hinglish": "Confirm kar dein: hum aapka {brand} order {date} ko {slot} mein deliver karenge. Book kar dein?",
        "ta": "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை {date} அன்று {slot} நேரத்தில் டெலிவரி செய்வோம். புக் செய்யலாமா?",
        "tanglish": "Confirm panna: unga {brand} order-a {date} {slot} deliver pannuvom. Book pannalama?",
    },
    "readback_address": {
        "en": "Just to confirm, the new delivery address is: {address}. Is this correct?",
        "hi": "पुष्टि कर दें, नया डिलीवरी पता है: {address}। क्या यह सही है?",
        "hinglish": "Confirm kar dein, naya delivery address hai: {address}. Kya yeh sahi hai?",
        "ta": "உறுதிப்படுத்த, புதிய டெலிவரி முகவரி: {address}. இது சரியா?",
        "tanglish": "Confirm panna, pudhu delivery address: {address}. Idhu sariya?",
    },
    "readback_address_and_reattempt": {
        "en": "Just to confirm: new address {address}, and delivery on {date}, in the {slot}. Is this correct?",
        "hi": "पुष्टि कर दें: नया पता {address}, और डिलीवरी {date} को {slot} में। क्या यह सही है?",
        "hinglish": "Confirm kar dein: naya address {address}, aur delivery {date} ko {slot} mein. Kya yeh sahi hai?",
        "ta": "உறுதிப்படுத்த: புதிய முகவரி {address}, டெலிவரி {date} அன்று {slot} நேரத்தில். இது சரியா?",
        "tanglish": "Confirm panna: pudhu address {address}, delivery {date} {slot}. Idhu sariya?",
    },
    "readback_prepaid": {
        "en": "Just to confirm: we'll switch your {brand} order ({amount}) to online payment and send you a secure payment link. Shall I go ahead?",
        "hi": "पुष्टि कर दें: हम आपके {brand} ऑर्डर ({amount}) को ऑनलाइन भुगतान में बदलकर सुरक्षित पेमेंट लिंक भेजेंगे। आगे बढ़ें?",
        "hinglish": "Confirm kar dein: hum aapke {brand} order ({amount}) ko online payment mein badal kar secure payment link bhejenge. Aage badhein?",
        "ta": "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை ({amount}) ஆன்லைன் பேமெண்ட்டாக மாற்றி பாதுகாப்பான லிங்க் அனுப்புவோம். தொடரலாமா?",
        "tanglish": "Confirm panna: unga {brand} order ({amount}) online payment-a maathi secure link anuppuvom. Continue pannalama?",
    },
    "readback_prepaid_and_reattempt": {
        "en": "Just to confirm: we'll switch your {brand} order ({amount}) to online payment, send you a secure payment link, and deliver on {date}, in the {slot}. Shall I go ahead?",
        "hi": "पुष्टि कर दें: हम आपके {brand} ऑर्डर ({amount}) को ऑनलाइन भुगतान में बदलेंगे, पेमेंट लिंक भेजेंगे, और {date} को {slot} में डिलीवर करेंगे। आगे बढ़ें?",
        "hinglish": "Confirm kar dein: hum aapke {brand} order ({amount}) ko online payment mein badlenge, payment link bhejenge, aur {date} ko {slot} mein deliver karenge. Aage badhein?",
        "ta": "உறுதிப்படுத்த: உங்கள் {brand} ஆர்டரை ({amount}) ஆன்லைன் பேமெண்ட்டாக மாற்றி லிங்க் அனுப்பி, {date} அன்று {slot} நேரத்தில் டெலிவரி செய்வோம். தொடரலாமா?",
        "tanglish": "Confirm panna: unga {brand} order ({amount}) online payment-a maathi link anuppi, {date} {slot} deliver pannuvom. Continue pannalama?",
    },
    "readback_rto_refused": {
        "en": "Understood. Shall we cancel the delivery and return the parcel to {brand}? If you'd still like it, I can book a new delivery day instead{prepaid_clause}.",
        "hi": "समझ गए। क्या हम डिलीवरी रद्द करके पार्सल {brand} को वापस भेज दें? अगर आपको अब भी चाहिए, तो मैं नया डिलीवरी दिन बुक कर सकता हूँ{prepaid_clause}।",
        "hinglish": "Samajh gaye. Kya hum delivery cancel karke parcel {brand} ko wapas bhej dein? Agar aapko ab bhi chahiye, toh main naya delivery din book kar sakta hoon{prepaid_clause}.",
        "ta": "புரிந்தது. டெலிவரியை ரத்து செய்து பார்சலை {brand}-க்கு திருப்பி அனுப்பலாமா? இன்னும் வேண்டுமென்றால் புதிய டெலிவரி நாளை புக் செய்யலாம்{prepaid_clause}.",
        "tanglish": "Puriyudhu. Delivery cancel panni parcel-a {brand}-ku thiruppi anuppalama? Innum venum-na pudhu delivery naal book pannalam{prepaid_clause}.",
    },
    "prepaid_clause": {
        "en": " (or switch to online payment if cash was the problem)",
        "hi": " (या कैश की दिक्कत हो तो ऑनलाइन भुगतान)",
        "hinglish": " (ya cash ki dikkat ho toh online payment)",
        "ta": " (பணப் பிரச்சினை என்றால் ஆன்லைன் பேமெண்ட்டும் செய்யலாம்)",
        "tanglish": " (cash problem-na online payment-um pannalam)",
    },
    "readback_rto_not_ordered": {
        "en": "This is a {brand} order for {item} ({amount}) placed under your name; sometimes a family member orders for you. If you're sure it isn't yours, shall we cancel it and return it to {brand}?",
        "hi": "यह आपके नाम पर {brand} का {item} का ऑर्डर ({amount}) है; कभी-कभी परिवार का कोई सदस्य ऑर्डर कर देता है। अगर आपको यकीन है कि यह आपका नहीं है, तो क्या हम इसे रद्द करके {brand} को वापस भेज दें?",
        "hinglish": "Yeh aapke naam par {brand} ka {item} ka order ({amount}) hai; kabhi-kabhi ghar ka koi aur order kar deta hai. Agar aapko yakeen hai ki yeh aapka nahi hai, toh kya hum ise cancel karke {brand} ko wapas bhej dein?",
        "ta": "இது உங்கள் பெயரில் {brand} {item} ஆர்டர் ({amount}); சில நேரம் குடும்பத்தினர் ஆர்டர் செய்திருக்கலாம். உங்களுடையது இல்லை என்று உறுதியாக இருந்தால், ரத்து செய்து {brand}-க்கு திருப்பி அனுப்பலாமா?",
        "tanglish": "Idhu unga per-la {brand} {item} order ({amount}); sila neram family-la yaaravadhu order pannirukkalam. Unga order illa-nu sure-na, cancel panni {brand}-ku thiruppi anuppalama?",
    },
    # ------------------------------------------------------------------ done
    "done_reattempt": {
        "en": "Booked ✅ Your {brand} order will be delivered on {date}, in the {slot}. Please keep {amount} ready in cash.",
        "hi": "बुक हो गया ✅ आपका {brand} ऑर्डर {date} को {slot} में डिलीवर होगा। कृपया {amount} कैश तैयार रखें।",
        "hinglish": "Book ho gaya ✅ Aapka {brand} order {date} ko {slot} mein deliver hoga. Please {amount} cash ready rakhiye.",
        "ta": "புக் ஆனது ✅ உங்கள் {brand} ஆர்டர் {date} அன்று {slot} நேரத்தில் டெலிவரி ஆகும். {amount} பணத்தைத் தயாராக வைத்திருங்கள்.",
        "tanglish": "Book aachu ✅ Unga {brand} order {date} {slot} deliver aagum. {amount} cash ready-a vechikonga.",
    },
    "done_reattempt_prepaid": {
        "en": "Booked ✅ Your {brand} order will be delivered on {date}, in the {slot}.",
        "hi": "बुक हो गया ✅ आपका {brand} ऑर्डर {date} को {slot} में डिलीवर होगा।",
        "hinglish": "Book ho gaya ✅ Aapka {brand} order {date} ko {slot} mein deliver hoga.",
        "ta": "புக் ஆனது ✅ உங்கள் {brand} ஆர்டர் {date} அன்று {slot} நேரத்தில் டெலிவரி ஆகும்.",
        "tanglish": "Book aachu ✅ Unga {brand} order {date} {slot} deliver aagum.",
    },
    "done_address": {
        "en": "Updated ✅ We'll deliver to {address}. If you'd like a specific day, just tell me ({days}).",
        "hi": "अपडेट हो गया ✅ हम {address} पर डिलीवर करेंगे। कोई खास दिन चाहिए तो बताइए ({days})।",
        "hinglish": "Update ho gaya ✅ Hum {address} par deliver karenge. Koi khaas din chahiye toh bataiye ({days}).",
        "ta": "புதுப்பிக்கப்பட்டது ✅ {address} முகவரிக்கு டெலிவரி செய்வோம். குறிப்பிட்ட நாள் வேண்டுமென்றால் சொல்லுங்கள் ({days}).",
        "tanglish": "Update aachu ✅ {address}-ku deliver pannuvom. Specific naal venum-na sollunga ({days}).",
    },
    "done_prepaid": {
        "en": "Done ✅ Here is your secure payment link: {link}. Once it's paid, tell me a day that suits you for delivery ({days}).",
        "hi": "हो गया ✅ आपका सुरक्षित पेमेंट लिंक: {link}। भुगतान के बाद डिलीवरी के लिए दिन बताइए ({days})।",
        "hinglish": "Ho gaya ✅ Aapka secure payment link: {link}. Payment ke baad delivery ke liye din bataiye ({days}).",
        "ta": "முடிந்தது ✅ உங்கள் பாதுகாப்பான பேமெண்ட் லிங்க்: {link}. பணம் செலுத்திய பிறகு டெலிவரிக்கு நாளைச் சொல்லுங்கள் ({days}).",
        "tanglish": "Mudinjudhu ✅ Unga secure payment link: {link}. Pay panna apram delivery-ku naal sollunga ({days}).",
    },
    "done_prepaid_nolink": {
        "en": "Done ✅ A secure payment link is on its way to you by SMS. Once it's paid, tell me a day that suits you for delivery ({days}).",
        "hi": "हो गया ✅ सुरक्षित पेमेंट लिंक SMS से आ रहा है। भुगतान के बाद डिलीवरी के लिए दिन बताइए ({days})।",
        "hinglish": "Ho gaya ✅ Secure payment link SMS se aa raha hai. Payment ke baad delivery ke liye din bataiye ({days}).",
        "ta": "முடிந்தது ✅ பாதுகாப்பான பேமெண்ட் லிங்க் SMS-ல் வரும். பணம் செலுத்திய பிறகு டெலிவரிக்கு நாளைச் சொல்லுங்கள் ({days}).",
        "tanglish": "Mudinjudhu ✅ Secure payment link SMS-la varum. Pay panna apram delivery-ku naal sollunga ({days}).",
    },
    "done_prepaid_and_reattempt": {
        "en": "Done ✅ Here is your secure payment link: {link}. Your {brand} order will be delivered on {date}, in the {slot}.",
        "hi": "हो गया ✅ आपका सुरक्षित पेमेंट लिंक: {link}। आपका {brand} ऑर्डर {date} को {slot} में डिलीवर होगा।",
        "hinglish": "Ho gaya ✅ Aapka secure payment link: {link}. Aapka {brand} order {date} ko {slot} mein deliver hoga.",
        "ta": "முடிந்தது ✅ உங்கள் பேமெண்ட் லிங்க்: {link}. உங்கள் {brand} ஆர்டர் {date} அன்று {slot} நேரத்தில் டெலிவரி ஆகும்.",
        "tanglish": "Mudinjudhu ✅ Unga payment link: {link}. Unga {brand} order {date} {slot} deliver aagum.",
    },
    "done_rto": {
        "en": "Done. The delivery is cancelled and the parcel will go back to {brand}. Thank you for letting us know.",
        "hi": "हो गया। डिलीवरी रद्द कर दी गई है और पार्सल {brand} को वापस जाएगा। बताने के लिए धन्यवाद।",
        "hinglish": "Ho gaya. Delivery cancel kar di gayi hai aur parcel {brand} ko wapas jayega. Batane ke liye thanks.",
        "ta": "முடிந்தது. டெலிவரி ரத்து செய்யப்பட்டது, பார்சல் {brand}-க்கு திருப்பி அனுப்பப்படும். தெரிவித்ததற்கு நன்றி.",
        "tanglish": "Mudinjudhu. Delivery cancel aachu, parcel {brand}-ku thiruppi pogum. Sonnadhukku nandri.",
    },
    "optout_done": {
        "en": "Done. You won't get any more messages from us about this order.",
        "hi": "ठीक है। इस ऑर्डर के बारे में अब आपको हमसे कोई संदेश नहीं मिलेगा।",
        "hinglish": "Theek hai. Is order ke baare mein ab aapko humse koi message nahi milega.",
        "ta": "சரி. இந்த ஆர்டர் பற்றி இனி உங்களுக்கு எங்களிடமிருந்து எந்த மெசேஜும் வராது.",
        "tanglish": "Sari. Indha order pathi ini ungalukku engakitta irundhu endha message-um varadhu.",
    },
    "optout_confirm_q": {
        "en": "Do you want us to stop all messages about this order? Reply STOP to confirm.",
        "hi": "क्या आप चाहते हैं कि हम इस ऑर्डर के बारे में सभी संदेश बंद कर दें? पुष्टि के लिए STOP लिखें।",
        "hinglish": "Kya aap chahte hain ki hum is order ke baare mein saare messages band kar dein? Confirm karne ke liye STOP likhiye.",
        "ta": "இந்த ஆர்டர் பற்றிய எல்லா மெசேஜ்களையும் நிறுத்த வேண்டுமா? உறுதிப்படுத்த STOP என்று அனுப்புங்கள்.",
        "tanglish": "Indha order pathi ella message-um niruthanuma? Confirm panna STOP-nu anuppunga.",
    },
    # ------------------------------------------------------------------ guard rails
    "no_promise": {
        "en": "I'm sorry, I can't offer a discount, refund or any change to the price. I can book a new delivery day for you ({days}), or return the parcel if you don't want it. What would you like?",
        "hi": "माफ़ कीजिए, मैं कोई छूट, रिफंड या कीमत में बदलाव नहीं कर सकता। मैं आपके लिए नया डिलीवरी दिन बुक कर सकता हूँ ({days}), या अगर आपको नहीं चाहिए तो पार्सल वापस भेज सकते हैं। आप क्या चाहेंगे?",
        "hinglish": "Sorry, main koi discount, refund ya price mein badlaav nahi kar sakta. Main aapke liye naya delivery din book kar sakta hoon ({days}), ya agar nahi chahiye toh parcel wapas bhej sakte hain. Aap kya chahenge?",
        "ta": "மன்னிக்கவும், தள்ளுபடி, ரீஃபண்ட் அல்லது விலை மாற்றம் எதுவும் செய்ய முடியாது. புதிய டெலிவரி நாளை புக் செய்யலாம் ({days}), அல்லது வேண்டாம் என்றால் பார்சலைத் திருப்பி அனுப்பலாம். என்ன செய்யலாம்?",
        "tanglish": "Sorry, discount, refund illana price change edhuvum panna mudiyadhu. Pudhu delivery naal book pannalam ({days}), illana vendam-na parcel-a thiruppi anuppalam. Enna pannalam?",
    },
    "redirect": {
        "en": "I can only help with your {brand} delivery here. {next}",
        "hi": "मैं यहाँ सिर्फ़ आपकी {brand} डिलीवरी में मदद कर सकता हूँ। {next}",
        "hinglish": "Main yahan sirf aapki {brand} delivery mein madad kar sakta hoon. {next}",
        "ta": "இங்கே உங்கள் {brand} டெலிவரிக்கு மட்டுமே உதவ முடியும். {next}",
        "tanglish": "Inga unga {brand} delivery-ku mattum dhaan help panna mudiyum. {next}",
    },
    "clarify": {
        "en": "Sorry, I didn't quite get that. {next}",
        "hi": "माफ़ कीजिए, मैं समझ नहीं पाया। {next}",
        "hinglish": "Sorry, main samajh nahi paaya. {next}",
        "ta": "மன்னிக்கவும், புரியவில்லை. {next}",
        "tanglish": "Sorry, puriyala. {next}",
    },
    "intro": {
        "en": "This is Dellivery, the courier for your {brand} order ({item}, {amount}). {next}",
        "hi": "यह Dellivery है, आपके {brand} ऑर्डर ({item}, {amount}) का कूरियर। {next}",
        "hinglish": "Yeh Dellivery hai, aapke {brand} order ({item}, {amount}) ka courier. {next}",
        "ta": "இது Dellivery, உங்கள் {brand} ஆர்டரின் ({item}, {amount}) கூரியர். {next}",
        "tanglish": "Idhu Dellivery, unga {brand} order ({item}, {amount}) courier. {next}",
    },
    "abuse_close": {
        "en": "I'm sorry for the trouble. I'll stop here, and our support team will look into it. If you'd still like the delivery, just reply with a day that suits you.",
        "hi": "असुविधा के लिए खेद है। मैं यहीं रुकता हूँ, हमारी सपोर्ट टीम इसे देखेगी। अगर आपको अब भी डिलीवरी चाहिए, तो बस कोई दिन बता दीजिए।",
        "hinglish": "Takleef ke liye sorry. Main yahin rukta hoon, hamari support team ise dekhegi. Agar aapko ab bhi delivery chahiye, toh bas koi din bata dijiye.",
        "ta": "சிரமத்திற்கு மன்னிக்கவும். இத்துடன் நிறுத்துகிறேன், எங்கள் சப்போர்ட் குழு இதைப் பார்க்கும். இன்னும் டெலிவரி வேண்டுமென்றால் ஒரு நாளைச் சொல்லுங்கள்.",
        "tanglish": "Siramathukku sorry. Ingaye niruthikiren, engal support team idha paarpanga. Innum delivery venum-na oru naal sollunga.",
    },
    "handoff": {
        "en": "I'm passing this to our support team; someone will reply here shortly.",
        "hi": "मैं यह बात हमारी सपोर्ट टीम तक पहुँचा रहा हूँ; जल्द ही कोई यहाँ जवाब देगा।",
        "hinglish": "Main yeh hamari support team tak pahuncha raha hoon; jaldi hi koi yahan reply karega.",
        "ta": "இதை எங்கள் சப்போர்ட் குழுவிடம் அனுப்புகிறேன்; விரைவில் ஒருவர் இங்கே பதில் அளிப்பார்.",
        "tanglish": "Idha engal support team-ku anuppuren; seekiram oruthar inga reply pannuvanga.",
    },
    "write_failed": {
        "en": "Sorry, I couldn't update this right now. I've alerted our support team and they'll get back to you here.",
        "hi": "माफ़ कीजिए, अभी यह अपडेट नहीं हो पाया। मैंने सपोर्ट टीम को बता दिया है, वे यहाँ आपसे संपर्क करेंगे।",
        "hinglish": "Sorry, abhi yeh update nahi ho paaya. Maine support team ko bata diya hai, woh yahan aapse contact karenge.",
        "ta": "மன்னிக்கவும், இப்போது இதைப் புதுப்பிக்க முடியவில்லை. சப்போர்ட் குழுவிடம் தெரிவித்துள்ளேன், அவர்கள் இங்கே தொடர்பு கொள்வார்கள்.",
        "tanglish": "Sorry, ippo idha update panna mudiyala. Support team-kitta sollirukken, avanga inga contact pannuvanga.",
    },
    "write_deferred": {
        "en": "Thanks, I'm updating our system now and will confirm here as soon as it's done.",
        "hi": "धन्यवाद, मैं अभी सिस्टम अपडेट कर रहा हूँ और होते ही यहाँ पुष्टि करूँगा।",
        "hinglish": "Thanks, main abhi system update kar raha hoon aur hote hi yahan confirm karunga.",
        "ta": "நன்றி, இப்போது சிஸ்டத்தைப் புதுப்பிக்கிறேன்; முடிந்ததும் இங்கே உறுதிப்படுத்துகிறேன்.",
        "tanglish": "Nandri, ippo system update panren; mudinjadhum inga confirm panren.",
    },
    "already_booked": {
        "en": "Your delivery is booked for {date}, in the {slot}. Want to change it? Just tell me the new day and time.",
        "hi": "आपकी डिलीवरी {date} को {slot} में बुक है। बदलना है? नया दिन और समय बताइए।",
        "hinglish": "Aapki delivery {date} ko {slot} mein book hai. Badalna hai? Naya din aur time bataiye.",
        "ta": "உங்கள் டெலிவரி {date} அன்று {slot} நேரத்தில் புக் ஆகியுள்ளது. மாற்ற வேண்டுமா? புதிய நாள், நேரத்தைச் சொல்லுங்கள்.",
        "tanglish": "Unga delivery {date} {slot} book aagirukku. Maathanuma? Pudhu naal, time sollunga.",
    },
    "already_resolved": {
        "en": "All set from our side for your {brand} order. If anything changes, just message here.",
        "hi": "आपके {brand} ऑर्डर के लिए हमारी तरफ़ से सब तैयार है। कुछ बदले तो यहाँ बताइए।",
        "hinglish": "Aapke {brand} order ke liye hamari taraf se sab set hai. Kuch badle toh yahan bataiye.",
        "ta": "உங்கள் {brand} ஆர்டருக்கு எங்கள் பக்கம் எல்லாம் தயார். ஏதாவது மாறினால் இங்கே சொல்லுங்கள்.",
        "tanglish": "Unga {brand} order-ku engal pakkam ellam ready. Edhavadhu maarina inga sollunga.",
    },
    "already_rto": {
        "en": "This order is already on its way back to {brand}. If you've changed your mind, I've let our support team know and they'll reply here.",
        "hi": "यह ऑर्डर पहले ही {brand} को वापस भेजा जा रहा है। अगर आपका मन बदल गया है, तो मैंने सपोर्ट टीम को बता दिया है, वे यहाँ जवाब देंगे।",
        "hinglish": "Yeh order pehle hi {brand} ko wapas ja raha hai. Agar aapka mann badal gaya hai, toh maine support team ko bata diya hai, woh yahan reply karenge.",
        "ta": "இந்த ஆர்டர் ஏற்கனவே {brand}-க்கு திருப்பி அனுப்பப்படுகிறது. மனம் மாறியிருந்தால் சப்போர்ட் குழுவிடம் சொல்லியுள்ளேன், அவர்கள் இங்கே பதில் அளிப்பார்கள்.",
        "tanglish": "Indha order already {brand}-ku thiruppi poitu irukku. Manasu maarirundha support team-kitta sollirukken, avanga inga reply pannuvanga.",
    },
    "thanks_ack": {
        "en": "You're welcome! 😊",
        "hi": "आपका स्वागत है! 😊",
        "hinglish": "Aapka swagat hai! 😊",
        "ta": "மகிழ்ச்சி! 😊",
        "tanglish": "Santhosham! 😊",
    },
    "reminder": {
        "en": "Hi {name}, a quick reminder about your {brand} order ({item}, {amount}). {next}",
        "hi": "नमस्ते {name}, आपके {brand} ऑर्डर ({item}, {amount}) के बारे में एक रिमाइंडर। {next}",
        "hinglish": "Namaste {name}, aapke {brand} order ({item}, {amount}) ke baare mein ek reminder. {next}",
        "ta": "வணக்கம் {name}, உங்கள் {brand} ஆர்டர் ({item}, {amount}) பற்றி ஒரு நினைவூட்டல். {next}",
        "tanglish": "Vanakkam {name}, unga {brand} order ({item}, {amount}) pathi oru reminder. {next}",
    },
}

SLOT_LABEL = {
    "en": {"morning": "morning", "afternoon": "afternoon", "evening": "evening"},
    "hi": {"morning": "सुबह", "afternoon": "दोपहर", "evening": "शाम"},
    "hinglish": {"morning": "subah", "afternoon": "dopahar", "evening": "shaam"},
    "ta": {"morning": "காலை", "afternoon": "மதியம்", "evening": "மாலை"},
    "tanglish": {"morning": "kaalai", "afternoon": "madhiyam", "evening": "maalai"},
}
_WEEKDAY = {
    "en": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "hi": ["सोमवार", "मंगलवार", "बुधवार", "गुरुवार", "शुक्रवार", "शनिवार", "रविवार"],
    "hinglish": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
    "ta": ["திங்கள்", "செவ்வாய்", "புதன்", "வியாழன்", "வெள்ளி", "சனி", "ஞாயிறு"],
    "tanglish": ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"],
}
_MONTH = {
    "en": ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"],
    "hi": ["जनवरी", "फ़रवरी", "मार्च", "अप्रैल", "मई", "जून", "जुलाई", "अगस्त", "सितंबर", "अक्टूबर", "नवंबर", "दिसंबर"],
    "ta": [
        "ஜனவரி",
        "பிப்ரவரி",
        "மார்ச்",
        "ஏப்ரல்",
        "மே",
        "ஜூன்",
        "ஜூலை",
        "ஆகஸ்ட்",
        "செப்டம்பர்",
        "அக்டோபர்",
        "நவம்பர்",
        "டிசம்பர்",
    ],
}
_REL = {
    "en": ("today", "tomorrow"),
    "hi": ("आज", "कल"),
    "hinglish": ("aaj", "kal"),
    "ta": ("இன்று", "நாளை"),
    "tanglish": ("innaiku", "naalai"),
}
_OR = {"en": "or", "hi": "या", "hinglish": "ya", "ta": "அல்லது", "tanglish": "illana"}


def date_label(d: dt.date, lang: str, today: dt.date) -> str:
    wd = _WEEKDAY.get(lang, _WEEKDAY["en"])[d.weekday()]
    month = _MONTH.get(lang, _MONTH["en"])[d.month - 1]
    base = f"{wd} {d.day} {month}" if lang in ("hi", "ta") else f"{wd}, {d.day} {month}"
    rel = _REL.get(lang, _REL["en"])
    word = rel[0] if d == today else rel[1] if d == today + dt.timedelta(days=1) else None
    if word is None:
        return base
    # English reads "on Tue, 22 Dec (tomorrow)"; the others read "kal (Tue, 22 Dec) ko"
    return f"{base} ({word})" if lang == "en" else f"{word} ({base})"


def days_label(days: list[dt.date], lang: str, today: dt.date) -> str:
    labels = [date_label(d, lang, today) for d in days]
    if not labels:
        return ""
    if len(labels) == 1:
        return labels[0]
    return ", ".join(labels[:-1]) + f" {_OR.get(lang, 'or')} " + labels[-1]


def slots_label(slots: list[str], lang: str) -> str:
    labels = [SLOT_LABEL.get(lang, SLOT_LABEL["en"])[s] for s in slots]
    if len(labels) <= 1:
        return "".join(labels)
    return ", ".join(labels[:-1]) + f" {_OR.get(lang, 'or')} " + labels[-1]


def amount_label(amount: int) -> str:
    return f"₹{amount:,}"


def render(key: str, lang: str, **params: Any) -> str:
    variants = T[key]
    tpl = variants.get(lang) or variants["en"]
    return tpl.format(**params)
