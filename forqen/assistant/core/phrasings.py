"""Questions in Hindi, Gujarati, Hinglish and Gujarati written in Latin letters, turned into the one English question each means.

Conservative on purpose: one known period phrase is taken out, and everything left must match a row here in full. Then the ordinary English matcher decides, with all its
rules. A question in Devanagari or Gujarati script that does not match in full is not matched at all, and goes to the AI path. No row ever guesses.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass

_DEVANAGARI = re.compile(r"[ऀ-ॿ]")
_GUJARATI = re.compile(r"[઀-૿]")


def answer_language(question: str, chosen: str) -> str:
    """The person's own language, unless the question itself is written in Hindi or Gujarati script. Hinglish is read, and answered in their language."""
    if _GUJARATI.search(question):
        return "gu"
    if _DEVANAGARI.search(question):
        return "hi"
    return chosen


def fold(text: str) -> str:
    """Spelling that varies and means the same: nukta (ज़/ज, ड़/ड), chandrabindu (ँ/ं), and case."""
    text = unicodedata.normalize("NFD", text.lower().replace("’", "'"))
    text = text.replace("़", "").replace("઼", "").replace("ँ", "ं").replace("ઁ", "ં")
    return unicodedata.normalize("NFC", text)


@dataclass(frozen=True)
class Row:
    english: str  # a question the English matcher sends to this intent
    hi: str
    hinglish: str
    gu: str
    gujlish: str


_ROWS = (
    Row("how is my business doing", r"(?:मेरा )?(?:बिज़नेस|धंधा|व्यापार) कैसा (?:चल रहा है|चल रहा|रहा|है)", r"(?:mera )?(?:business|dhandha|vyapar) kaisa (?:chal raha hai|raha|hai)", r"(?:મારો )?(?:બિઝનેસ|ધંધો|વેપાર) કેવો (?:ચાલે છે|રહ્યો|છે)", r"(?:maro )?(?:business|dhandho|vepar) kevo (?:chale chhe|rahyo|chhe)"),
    Row("my revenue and expenses", r"(?:कमाई|आमदनी|रेवेन्यू) और खर्च(?: कितना (?:है|था|रहा))?", r"(?:kamai|aamdani|revenue) aur kharch(?:a)?(?: kitna (?:hai|tha|raha))?", r"(?:આવક|રેવન્યુ) અને ખર્ચ(?: કેટલો (?:છે|હતો|રહ્યો))?", r"(?:aavak|revenue) ane kharch(?: ketlo (?:chhe|hato|rahyo))?"),
    Row("what is my net profit", r"(?:मेरा |कुल )?(?:मुनाफ़ा|फ़ायदा|प्रॉफ़िट)(?: कितना)?(?: हुआ| है| था| रहा)?", r"(?:mera |kul )?(?:munafa|fayda|profit)(?: kitna)?(?: hua| hai| tha| raha)?", r"(?:મારો |કુલ )?(?:નફો|પ્રોફિટ)(?: કેટલો)?(?: થયો| છે| હતો| રહ્યો)?", r"(?:maro |kul )?(?:nafo|profit)(?: ketlo)?(?: thayo| chhe| hato| rahyo)?"),
    Row("what are my top expenses", r"सबसे (?:बड़े|ज़्यादा) खर्चे?(?: कौन से| क्या)?(?: हैं| थे)?", r"sabse (?:bade|zyada|jyada) kharche?(?: kaun se| kya)?(?: hain| the)?", r"સૌથી (?:મોટા|વધુ) ખર્ચ(?: કયા| શું)?(?: છે| હતા)?", r"sauthi (?:mota|vadhu) kharch(?: kaya| shu)?(?: chhe| hata)?"),
    Row("why did my expenses go up", r"खर्चा? क्यों बढ़ा", r"kharcha? kyu(?:n)? badha", r"ખર્ચ કેમ વધ્યો", r"kharch kem vadhyo"),
    Row("show my unpaid invoices", r"(?:बकाया|पेंडिंग) (?:बिल|इनवॉइस)(?: कौन से हैं)?", r"(?:bakaya|pending|unpaid) (?:bill|invoice)s?(?: kaun se hain)?", r"(?:બાકી|પેન્ડિંગ) (?:બિલ|ઇન્વોઇસ)(?: કયા છે)?", r"(?:baki|pending) (?:bill|invoice)s?(?: kaya chhe)?"),
    Row("how much cash do i have", r"(?:मेरे पास )?कितना (?:कैश|पैसा) है", r"(?:mere paas )?kitna (?:cash|paisa) hai", r"(?:મારી પાસે )?કેટલા (?:રૂપિયા|પૈસા) છે|(?:મારી પાસે )?કેટલી કેશ છે", r"(?:mari pase )?ketla (?:rupiya|paisa) chhe|(?:mari pase )?ketli cash chhe"),
    Row("find unusual transactions", r"(?:कोई )?(?:अजीब|असामान्य) (?:लेन-?देन|ट्रांज़ैक्शन)(?: है| हैं)?", r"(?:koi )?(?:ajeeb|unusual) (?:len-?den|transaction)s?(?: hai| hain)?", r"(?:કોઈ )?(?:અસામાન્ય|અજુગતા) (?:વ્યવહાર|ટ્રાન્ઝેક્શન)(?: છે)?", r"(?:koi )?(?:ajugta|unusual) (?:vyavhar|transaction)s?(?: chhe)?"),
    Row("monthly trend", r"महीने वार (?:ट्रेंड|हिसाब)", r"(?:mahine ?war|monthly) (?:trend|hisab)", r"મહિના વાર (?:ટ્રેન્ડ|હિસાબ)", r"(?:mahina ?var|monthly) (?:trend|hisab)"),
    Row("who should i call", r"(?:मुझे )?किसे (?:कॉल|फ़ोन) करना (?:है|चाहिए)", r"(?:mujhe )?kise (?:call|phone) karna (?:hai|chahiye)", r"(?:મારે )?કોને (?:કોલ|ફોન) કરવો (?:છે|જોઈએ)", r"(?:mare )?kone (?:call|phone) karvo (?:chhe|joiye)"),
    Row("who owes me the most", r"सबसे ज़्यादा (?:पैसा|पेमेंट) (?:किसका बाकी है|कौन देगा)", r"sabse (?:zyada|jyada) (?:paisa|payment) (?:kiska baki hai|kaun dega)", r"સૌથી વધુ (?:પૈસા|પેમેન્ટ) (?:કોનું બાકી છે|કોણ આપશે)", r"sauthi vadhu (?:paisa|payment) (?:konu baki chhe|kon aapshe)"),
    Row("who pays late", r"कौन (?:देर से|लेट) (?:पेमेंट करता है|देता है)", r"kaun (?:der se|late) (?:payment karta hai|deta hai)", r"કોણ (?:મોડું|લેટ) (?:પેમેન્ટ કરે છે|આપે છે)", r"kon (?:modu|late) (?:payment kare chhe|aape chhe)"),
    Row("did anyone promise to pay", r"(?:किसी ने|कौन) पेमेंट का वादा (?:किया|किया है)", r"(?:kisi ne|kaun) payment ka vada (?:kiya|kiya hai)", r"કોઈએ પેમેન્ટનું વચન આપ્યું(?: છે)?", r"koiye payment nu vachan aapyu(?: chhe)?"),
    Row("what do i owe", r"(?:मुझे )?कितना (?:देना बाकी है|देना है)", r"(?:mujhe )?kitna (?:dena baki hai|dena hai)", r"(?:મારે )?કેટલું (?:આપવાનું બાકી છે|આપવાનું છે)", r"(?:mare )?ketlu (?:aapvanu baki chhe|aapvanu chhe)"),
    Row("which bills are due", r"(?:कौन से )?बिल (?:ड्यू|देने) हैं", r"(?:kaun se )?bill (?:due|dene) hain", r"(?:કયા )?બિલ (?:ડ્યૂ|ભરવાના) છે", r"(?:kaya )?bill (?:due|bharvana) chhe"),
    Row("which bills are overdue", r"(?:कौन से )?बिल (?:ओवरड्यू|लेट) हैं", r"(?:kaun se )?bill (?:overdue|late) hain", r"(?:કયા )?બિલ (?:ઓવરડ્યૂ|લેટ) છે", r"(?:kaya )?bill (?:overdue|late) chhe"),
    Row("will i run short of cash", r"क्या (?:कैश|पैसे) की कमी होगी", r"kya (?:cash|paise) ki kami hogi", r"શું (?:કેશ|પૈસા)ની (?:ઘટ|ખેંચ) પડશે", r"shu (?:cash|paisa) ni (?:ghat|khench) padshe"),
    Row("what is my lowest balance", r"सबसे कम बैलेंस कितना (?:है|होगा)", r"sabse kam balance kitna (?:hai|hoga)", r"સૌથી ઓછું બેલેન્સ કેટલું (?:છે|હશે)", r"sauthi ochhu balance ketlu (?:chhe|hashe)"),
    Row("how much cash will i have", r"कितना (?:कैश|पैसा) होगा", r"kitna (?:cash|paisa) hoga", r"કેટલા (?:રૂપિયા|પૈસા) હશે", r"ketla (?:rupiya|paisa) hashe"),
    Row("which quotations are pending", r"(?:कौन से )?कोटेशन पेंडिंग हैं", r"(?:kaun se )?quotation pending hain", r"(?:કયા )?ક્વોટેશન પેન્ડિંગ છે", r"(?:kaya )?quotation pending chhe"),
    Row("how much did i invoice", r"कितने का (?:बिल|इनवॉइस) बनाया", r"kitne ka (?:bill|invoice) banaya", r"કેટલાનું (?:બિલ|ઇન્વોઇસ) બનાવ્યું", r"ketla nu (?:bill|invoice) banavyu"),
    Row("what data do you have", r"(?:तुम्हारे|आपके) पास क्या डेटा है", r"(?:tumhare|aapke) paas kya data hai", r"તમારી પાસે શું ડેટા છે", r"tamari pase shu data chhe"),
    Row("how were my sales", r"(?:बिक्री|सेल्स) कैसी (?:रही|है)", r"(?:bikri|sales) kaisi (?:rahi|hai)", r"(?:વેચાણ|સેલ્સ) કેવું (?:રહ્યું|છે)", r"(?:vechan|sales) kevu (?:rahyu|chhe)"),
    Row("which products sold best", r"कौन सा (?:सामान|प्रोडक्ट) सबसे ज़्यादा बिका", r"kaun sa (?:saman|product) sabse (?:zyada|jyada) bika", r"કયો (?:માલ|પ્રોડક્ટ) સૌથી વધુ વેચાયો", r"kayo (?:maal|product) sauthi vadhu vechayo"),
    Row("who are my top customers", r"(?:मेरे )?सबसे बड़े (?:कस्टमर|ग्राहक) कौन (?:हैं|थे)", r"(?:mere )?sabse bade (?:customer|grahak) kaun (?:hain|the)", r"(?:મારા )?સૌથી મોટા (?:ગ્રાહક|કસ્ટમર) કોણ (?:છે|હતા)", r"(?:mara )?sauthi mota (?:grahak|customer) kon (?:chhe|hata)"),
    Row("which channel brings the most orders", r"किस चैनल से सबसे ज़्यादा ऑर्डर (?:आते हैं|आए)", r"kis channel se sabse (?:zyada|jyada) order (?:aate hain|aaye)", r"કયા ચેનલથી સૌથી વધુ ઓર્ડર (?:આવે છે|આવ્યા)", r"kaya channel thi sauthi vadhu order (?:aave chhe|aavya)"),
    Row("which days are busiest", r"कौन से दिन सबसे ज़्यादा (?:बिक्री|काम) (?:होती है|होता है)", r"kaun se din sabse (?:zyada|jyada) (?:bikri|kaam) (?:hoti|hota) hai", r"કયા દિવસે સૌથી વધુ (?:વેચાણ|કામ) થાય છે", r"kaya divase sauthi vadhu (?:vechan|kaam) thay chhe"),
    Row("which customers stopped buying", r"किन (?:कस्टमर|ग्राहकों) ने (?:खरीदना|ऑर्डर देना) बंद कर दिया", r"kin (?:customer|customers|grahakon) ne (?:kharidna|order dena) band kar diya", r"કયા (?:ગ્રાહકોએ|કસ્ટમરે) (?:ખરીદવાનું|ઓર્ડર આપવાનું) બંધ કર્યું", r"kaya (?:grahako|customer) e (?:kharidvanu|order aapvanu) bandh karyu"),
    Row("which supplier prices went up", r"किस सप्लायर के (?:भाव|दाम) बढ़े", r"kis supplier ke (?:bhav|daam) badhe", r"કયા સપ્લાયરના ભાવ વધ્યા", r"kaya supplier na bhav vadhya"),
    Row("what is expiring", r"क्या एक्सपायर होने वाला है", r"kya expire hone wala hai", r"શું એક્સપાયર થવાનું છે", r"shu expire thavanu chhe"),
    Row("do i have expired stock", r"(?:क्या )?एक्सपायर्ड (?:स्टॉक|माल) है", r"(?:kya )?expired (?:stock|maal) hai", r"(?:શું )?એક્સપાયર થયેલો (?:સ્ટોક|માલ) છે", r"(?:shu )?expire thayelo (?:stock|maal) chhe"),
    Row("what is running low", r"(?:क्या|कौन सा) (?:स्टॉक|माल) कम (?:है|हो रहा है)", r"(?:kya|kaun sa) (?:stock|maal) kam (?:hai|ho raha hai)", r"(?:શું|કયો) (?:સ્ટોક|માલ) ઓછો (?:છે|થઈ રહ્યો છે)", r"(?:shu|kayo) (?:stock|maal) ochho (?:chhe|thai rahyo chhe)"),
    Row("what is not selling", r"क्या नहीं बिक रहा(?: है)?", r"kya nahi bik raha(?: hai)?", r"શું નથી વેચાતું", r"shu nathi vechatu"),
    Row("how much stock do i have", r"कितना स्टॉक है", r"kitna stock hai", r"કેટલો સ્ટોક છે", r"ketlo stock chhe"),
    Row("how much did i buy", r"कितनी खरीदारी (?:की|हुई)", r"kitni (?:kharidari|purchase) (?:ki|hui)", r"કેટલી ખરીદી (?:કરી|થઈ)", r"ketli kharidi (?:kari|thai)"),
    Row("what did i use most", r"सबसे ज़्यादा क्या इस्तेमाल हुआ", r"sabse (?:zyada|jyada) kya (?:istemal|use) hua", r"સૌથી વધુ શું વપરાયું", r"sauthi vadhu shu vaprayu"),
    Row("is any stock missing", r"(?:क्या )?कोई स्टॉक कम निकला|(?:क्या )?स्टॉक गायब है", r"(?:kya )?koi stock kam nikla|(?:kya )?stock gayab hai", r"(?:શું )?કોઈ સ્ટોક ઓછો નીકળ્યો|(?:શું )?સ્ટોક ગાયબ છે", r"(?:shu )?koi stock ochho niklyo|(?:shu )?stock gayab chhe"),
    Row("why are my sales higher than revenue received", r"(?:मेरी )?बिक्री मिली कमाई से ज़्यादा क्यों है", r"(?:meri )?(?:sales|bikri) (?:mili )?(?:kamai|revenue) se (?:zyada|jyada) kyu(?:n)? hai", r"(?:મારું )?વેચાણ મળેલી આવકથી વધુ કેમ છે", r"(?:maru )?vechan maleli aavak thi vadhu kem chhe"),
    Row("why did i make a loss", r"(?:नुकसान|लॉस) क्यों हुआ", r"(?:nuksan|loss) kyu(?:n)? hua", r"(?:નુકસાન|ખોટ) કેમ થયું|ખોટ કેમ થઈ", r"(?:nuksan|khot) kem (?:thayu|thai)"),
    Row("what is my salary bill", r"(?:सैलरी|तनख़्वाह) का (?:बिल|खर्च) कितना (?:है|था|रहा)", r"(?:salary|tankhwah) ka (?:bill|kharch) kitna (?:hai|tha|raha)", r"(?:સેલરી|પગાર)નો (?:ખર્ચ|બિલ) કેટલો (?:છે|હતો|રહ્યો)", r"(?:salary|pagar) no (?:kharch|bill) ketlo (?:chhe|hato|rahyo)"),
    Row("who has an advance outstanding", r"किसका एडवांस बाकी है", r"kiska advance baki hai", r"કોનો એડવાન્સ બાકી છે", r"kono advance baki chhe"),
    Row("who was absent", r"कौन (?:ग़ैरहाज़िर|छुट्टी पर) (?:था|रहा)", r"kaun (?:absent|chutti par) (?:tha|raha)", r"કોણ (?:ગેરહાજર|રજા પર) (?:હતું|હતા)", r"kon (?:gerhajar|absent|raja par) (?:hatu|hata)"),
    Row("what is due", r"क्या (?:ड्यू है|करना बाकी है)", r"kya (?:due hai|karna baki hai)", r"શું (?:ડ્યૂ છે|કરવાનું બાકી છે)", r"shu (?:due chhe|karvanu baki chhe)"),
    Row("which tasks are overdue", r"कौन से काम (?:लेट|ओवरड्यू) हैं", r"kaun se (?:kaam|task) (?:late|overdue) hain", r"કયા કામ (?:લેટ|ઓવરડ્યૂ) છે", r"kaya (?:kaam|task) (?:late|overdue) chhe"),
    Row("what do i need to do", r"(?:मुझे )?क्या करना है", r"(?:mujhe )?kya karna hai", r"(?:મારે )?શું કરવાનું છે", r"(?:mare )?shu karvanu chhe"),
    Row("which reminders are coming up", r"कौन से रिमाइंडर आने वाले हैं", r"kaun se reminder aane wale hain", r"કયા રિમાઇન્ડર આવવાના છે", r"kaya reminder aavvana chhe"),
    Row("who has the most tasks", r"सबसे ज़्यादा काम किसके पास है", r"sabse (?:zyada|jyada) (?:kaam|task) kiske paas hai", r"સૌથી વધુ કામ કોની પાસે છે", r"sauthi vadhu (?:kaam|task) koni pase chhe"),
    Row("what needs my attention", r"किस चीज़ पर ध्यान देना (?:है|चाहिए)", r"kis cheez par dhyan dena (?:hai|chahiye)", r"શેના પર ધ્યાન આપવું (?:છે|જોઈએ)", r"shena par dhyan aapvu (?:chhe|joiye)"),
    Row("anything urgent", r"कुछ ज़रूरी है", r"kuch (?:zaroori|jaruri|urgent) hai", r"કંઈ જરૂરી છે", r"kai (?:jaruri|urgent) chhe"),
    # Phase 8.2: the help questions a new business sees on Home (forqen/assistant/help_plugin.py).
    Row("how do i import my bank statement", r"(?:मैं )?(?:अपना )?बैंक स्टेटमेंट कैसे (?:इम्पोर्ट|अपलोड) (?:करूं|करें|करू)", r"(?:main |mai )?(?:apna )?bank statement kaise (?:import|upload) (?:karu|karun|karen|kare)", r"(?:હું )?(?:મારું )?બેંક સ્ટેટમેન્ટ કેવી રીતે (?:ઇમ્પોર્ટ|અપલોડ) (?:કરું|કરવું)", r"(?:hu )?(?:maru )?bank statement kevi rite (?:import|upload) (?:karu|karvu)"),
    Row("what can ForQen do for my shop", r"(?i:ForQen) (?:मेरी )?(?:दुकान|बिजनेस|व्यापार) के लिए क्या कर सकता है", r"(?i:ForQen) (?:meri )?(?:dukan|business|vyapar) ke liye kya kar sakta hai", r"(?i:ForQen) (?:મારી )?(?:દુકાન|બિઝનેસ|વેપાર|ધંધા) માટે શું કરી શકે(?: છે)?", r"(?i:ForQen) (?:mari )?(?:dukan|business|vepar) mate shu kari shake(?: chhe)?"),
)
ROWS = _ROWS
_SUBJECT = (r"(?P<subject>[a-z0-9][a-z0-9 .\-]*) (?:का|के लिए) सबसे सस्ता (?:सप्लायर )?कौन है", r"(?P<subject>[a-z0-9][a-z0-9 .\-]*) (?:ka|ke liye) sabse sasta (?:supplier )?kaun hai",
            r"(?P<subject>[a-z0-9][a-z0-9 .\-]*) (?:નો|માટે) સૌથી સસ્તો (?:સપ્લાયર )?કોણ છે", r"(?P<subject>[a-z0-9][a-z0-9 .\-]*) (?:no|mate) sauthi sasto (?:supplier )?kon chhe")  # fmt: skip

_SUFFIX_HI = r"(?: का| की| के| में| से)?"
_SUFFIX_LAT = r"(?: ka| ki| ke| me| mein| se| no| ni| nu| na| ma)?"
_SUFFIX_GU = r"(?: નો| ની| નું| ના| માં| થી)?"
# Each to the English period words the ordinary matcher understands.
_PERIODS = (
    (r"पिछले महीने" + _SUFFIX_HI, "last month"), (r"इस महीने" + _SUFFIX_HI, "this month"), (r"पिछले (?:3|तीन) महीने?" + _SUFFIX_HI, "last 3 months"), (r"पिछले (?:6|छह) महीने?" + _SUFFIX_HI, "last 6 months"),
    (r"इस (?:वित्त|फ़ाइनेंशियल) (?:वर्ष|साल|ईयर)" + _SUFFIX_HI, "this financial year"), (r"पिछले (?:वित्त|फ़ाइनेंशियल) (?:वर्ष|साल|ईयर)" + _SUFFIX_HI, "last financial year"),
    (r"इस हफ़्ते" + _SUFFIX_HI, "this week"), (r"पिछले हफ़्ते" + _SUFFIX_HI, "last week"), (r"आज" + _SUFFIX_HI, "today"), (r"अगले 30 दिन(?:ों)?" + _SUFFIX_HI, "in the next 30 days"),
    (r"(?:pichle|pichhle|last) (?:mahine|month)" + _SUFFIX_LAT, "last month"), (r"(?:is|this) (?:mahine|month)" + _SUFFIX_LAT, "this month"), (r"pichle (?:3|teen) mahine?" + _SUFFIX_LAT, "last 3 months"), (r"pichle (?:6|chhe|che) mahine?" + _SUFFIX_LAT, "last 6 months"),
    (r"is (?:financial year|vitt varsh)" + _SUFFIX_LAT, "this financial year"), (r"(?:pichle|last) (?:financial year|vitt varsh)" + _SUFFIX_LAT, "last financial year"), (r"(?:is|this) (?:hafte|week)" + _SUFFIX_LAT, "this week"), (r"(?:pichle|last) (?:hafte|week)" + _SUFFIX_LAT, "last week"),
    (r"(?:aaj|today)" + _SUFFIX_LAT, "today"), (r"agle 30 din" + _SUFFIX_LAT, "in the next 30 days"),
    (r"ગયા મહિને" + _SUFFIX_GU + r"|ગયા મહિના" + _SUFFIX_GU, "last month"), (r"આ મહિને" + _SUFFIX_GU + r"|આ મહિના" + _SUFFIX_GU, "this month"), (r"છેલ્લા (?:3|ત્રણ) મહિના" + _SUFFIX_GU, "last 3 months"), (r"છેલ્લા (?:6|છ) મહિના" + _SUFFIX_GU, "last 6 months"),
    (r"આ નાણાકીય વર્ષ" + _SUFFIX_GU + r"|આ નાણાકીય વર્ષે", "this financial year"), (r"ગયા નાણાકીય વર્ષ" + _SUFFIX_GU + r"|ગયા નાણાકીય વર્ષે", "last financial year"), (r"આ અઠવાડિયે" + _SUFFIX_GU + r"|આ અઠવાડિયા" + _SUFFIX_GU, "this week"), (r"ગયા અઠવાડિયે" + _SUFFIX_GU + r"|ગયા અઠવાડિયા" + _SUFFIX_GU, "last week"),
    (r"આજે" + _SUFFIX_GU, "today"), (r"આવતા 30 દિવસ" + _SUFFIX_GU, "in the next 30 days"),
    (r"gaya mahine" + _SUFFIX_LAT + r"|gaya mahina" + _SUFFIX_LAT, "last month"), (r"aa mahine" + _SUFFIX_LAT + r"|aa mahina" + _SUFFIX_LAT, "this month"), (r"chhella (?:3|tran) mahina" + _SUFFIX_LAT, "last 3 months"), (r"chhella (?:6|chh) mahina" + _SUFFIX_LAT, "last 6 months"),
    (r"aa athvadiye" + _SUFFIX_LAT + r"|aa athvadiya" + _SUFFIX_LAT, "this week"), (r"gaya athvadiye" + _SUFFIX_LAT + r"|gaya athvadiya" + _SUFFIX_LAT, "last week"), (r"aaje" + _SUFFIX_LAT, "today"), (r"aavta 30 divas" + _SUFFIX_LAT, "in the next 30 days"),
)  # fmt: skip
_POLITE = re.compile(r"\b(?:बताओ|बताइए|बताएं|दिखाओ|दिखाइए|batao|bataiye|dikhao|dikhaiye|બતાવો|કહો|જણાવો|batavo|kaho|janavo|please|plz)\b|(?:^|\s)(?:बताओ|बताइए|बताएं|दिखाओ|दिखाइए|બતાવો|કહો|જણાવો)(?=\s|$)")
_PUNCTUATION = re.compile(r"[?!.,;:।॥]+")
_COMPILED_PERIODS = tuple((re.compile(rf"(?<![\wऀ-ॿ઀-૿])(?:{fold(p)})(?![\wऀ-ॿ઀-૿])"), english) for p, english in _PERIODS)
_COMPILED_ROWS = tuple((row, tuple(re.compile(fold(p)) for p in (row.hi, row.hinglish, row.gu, row.gujlish))) for row in ROWS)
_COMPILED_SUBJECT = tuple(re.compile(fold(p).replace("(?p<", "(?P<")) for p in _SUBJECT)


def _spaces(text: str) -> str:
    return " ".join(text.split())


def canonical_question(question: str) -> str | None:
    """The English question this one means, or None when it is not one of these. English questions come back None too, and take their usual path."""
    text = _spaces(_PUNCTUATION.sub(" ", _POLITE.sub(" ", fold(question))))
    for pattern in _COMPILED_SUBJECT:
        if match := pattern.fullmatch(text):
            return f"who is cheapest for {match['subject']}"
    found = [(m, english) for pattern, english in _COMPILED_PERIODS for m in pattern.finditer(text)]
    # the longest reading of the same words wins ("aaje" over "aaj")
    found = [(m, e) for m, e in found if not any(o is not m and o.start() <= m.start() and m.end() <= o.end() and (o.end() - o.start()) > (m.end() - m.start()) for o, _ in found)]
    if len(found) > 1:
        return None
    period = ""
    if found:
        match, period = found[0]
        text = _spaces(text[: match.start()] + " " + text[match.end() :])
    for row, patterns in _COMPILED_ROWS:
        if any(p.fullmatch(text) for p in patterns):
            return _spaces(f"{row.english} {period}")
    return None


def is_indian_script(question: str) -> bool:
    return bool(_DEVANAGARI.search(question) or _GUJARATI.search(question))


__all__ = ["ROWS", "answer_language", "canonical_question", "fold", "is_indian_script"]
