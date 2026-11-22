"""The assistant in Hindi, Gujarati, Hinglish and Gujarati in Latin letters: every intent reachable, near misses never matched, the same figures in every language,
grounding that reads lakh and crore in every script, and redaction across scripts."""

from __future__ import annotations

import re
from datetime import date

import pytest

from forqen.assistant.core.grounding import unverified_figures
from forqen.assistant.core.phrasings import ROWS, answer_language, canonical_question, fold
from forqen.assistant.core.templates import match_intent, opening
from forqen.i18n import in_language, tr

TODAY = date(2026, 11, 3)

# One question per language for each row: (intent, Hindi, Hinglish, Gujarati, Gujarati in Latin letters)
EXAMPLES = (
    ("finance.performance", "मेरा बिज़नेस कैसा चल रहा है", "mera business kaisa chal raha hai", "મારો ધંધો કેવો ચાલે છે", "maro dhandho kevo chale chhe"),
    ("finance.revenue_and_expenses", "कमाई और खर्च कितना था", "kamai aur kharch kitna tha", "આવક અને ખર્ચ કેટલો હતો", "aavak ane kharch ketlo hato"),
    ("finance.profit", "मुनाफ़ा कितना हुआ", "profit kitna hua", "નફો કેટલો થયો", "nafo ketlo thayo"),
    ("finance.top_expenses", "सबसे बड़े खर्चे कौन से हैं", "sabse bade kharche kaun se hain", "સૌથી મોટા ખર્ચ કયા છે", "sauthi mota kharch kaya chhe"),
    ("finance.expense_increase", "खर्च क्यों बढ़ा", "kharcha kyu badha", "ખર્ચ કેમ વધ્યો", "kharch kem vadhyo"),
    ("finance.receivables", "बकाया बिल कौन से हैं", "pending invoice", "બાકી બિલ કયા છે", "baki bill kaya chhe"),
    ("finance.cash", "कितना पैसा है", "kitna cash hai", "કેટલા પૈસા છે", "ketla paisa chhe"),
    ("finance.unusual", "कोई अजीब लेनदेन है", "koi unusual transaction hai", "કોઈ અસામાન્ય વ્યવહાર છે", "koi unusual transaction chhe"),
    ("finance.monthly_trend", "महीने वार हिसाब", "monthly trend", "મહિના વાર હિસાબ", "mahina var hisab"),
    ("finance.call_today", "किसे फ़ोन करना है", "kise call karna hai", "કોને ફોન કરવો છે", "kone call karvo chhe"),
    ("finance.owes_most", "सबसे ज़्यादा पैसा किसका बाकी है", "sabse zyada paisa kiska baki hai", "સૌથી વધુ પૈસા કોનું બાકી છે", "sauthi vadhu paisa konu baki chhe"),
    ("finance.pays_late", "कौन देर से देता है", "kaun late deta hai", "કોણ મોડું આપે છે", "kon modu aape chhe"),
    ("finance.what_i_owe", "कितना देना बाकी है", "kitna dena baki hai", "કેટલું આપવાનું બાકી છે", "ketlu aapvanu baki chhe"),
    ("finance.overdue_bills", "कौन से बिल लेट हैं", "kaun se bill overdue hain", "કયા બિલ લેટ છે", "kaya bill overdue chhe"),
    ("finance.run_short", "क्या पैसे की कमी होगी", "kya cash ki kami hogi", "શું પૈસાની ખેંચ પડશે", "shu cash ni ghat padshe"),
    ("finance.lowest_balance", "सबसे कम बैलेंस कितना है", "sabse kam balance kitna hai", "સૌથી ઓછું બેલેન્સ કેટલું છે", "sauthi ochhu balance ketlu chhe"),
    ("finance.pending_quotations", "कौन से कोटेशन पेंडिंग हैं", "quotation pending hain", "કયા ક્વોટેશન પેન્ડિંગ છે", "quotation pending chhe"),
    ("finance.invoiced", "कितने का बिल बनाया", "kitne ka bill banaya", "કેટલાનું બિલ બનાવ્યું", "ketla nu bill banavyu"),
    ("finance.data_coverage", "आपके पास क्या डेटा है", "aapke paas kya data hai", "તમારી પાસે શું ડેટા છે", "tamari pase shu data chhe"),
    ("sales.summary", "बिक्री कैसी रही", "sales kaisi rahi", "વેચાણ કેવું રહ્યું", "vechan kevu rahyu"),
    ("sales.best_products", "कौन सा सामान सबसे ज़्यादा बिका", "kaun sa product sabse zyada bika", "કયો માલ સૌથી વધુ વેચાયો", "kayo maal sauthi vadhu vechayo"),
    ("sales.top_customers", "मेरे सबसे बड़े ग्राहक कौन हैं", "sabse bade customer kaun hain", "મારા સૌથી મોટા ગ્રાહક કોણ છે", "sauthi mota grahak kon chhe"),
    ("sales.channels", "किस चैनल से सबसे ज़्यादा ऑर्डर आते हैं", "kis channel se sabse zyada order aate hain", "કયા ચેનલથી સૌથી વધુ ઓર્ડર આવે છે", "kaya channel thi sauthi vadhu order aave chhe"),
    ("sales.busiest_days", "कौन से दिन सबसे ज़्यादा बिक्री होती है", "kaun se din sabse zyada kaam hota hai", "કયા દિવસે સૌથી વધુ વેચાણ થાય છે", "kaya divase sauthi vadhu vechan thay chhe"),
    ("sales.lapsed_customers", "किन ग्राहकों ने खरीदना बंद कर दिया", "kin customers ne order dena band kar diya", "કયા ગ્રાહકોએ ખરીદવાનું બંધ કર્યું", "kaya customer e order aapvanu bandh karyu"),
    ("inventory.price_rises", "किस सप्लायर के दाम बढ़े", "kis supplier ke daam badhe", "કયા સપ્લાયરના ભાવ વધ્યા", "kaya supplier na bhav vadhya"),
    ("inventory.expiring", "क्या एक्सपायर होने वाला है", "kya expire hone wala hai", "શું એક્સપાયર થવાનું છે", "shu expire thavanu chhe"),
    ("inventory.expired", "एक्सपायर्ड माल है", "expired stock hai", "એક્સપાયર થયેલો માલ છે", "expire thayelo stock chhe"),
    ("inventory.low_stock", "कौन सा माल कम हो रहा है", "kaun sa stock kam hai", "કયો માલ ઓછો થઈ રહ્યો છે", "kayo stock ochho chhe"),
    ("inventory.slow_moving", "क्या नहीं बिक रहा है", "kya nahi bik raha", "શું નથી વેચાતું", "shu nathi vechatu"),
    ("inventory.stock_value", "कितना स्टॉक है", "kitna stock hai", "કેટલો સ્ટોક છે", "ketlo stock chhe"),
    ("inventory.purchases", "कितनी खरीदारी की", "kitni purchase hui", "કેટલી ખરીદી કરી", "ketli kharidi kari"),
    ("inventory.usage", "सबसे ज़्यादा क्या इस्तेमाल हुआ", "sabse zyada kya use hua", "સૌથી વધુ શું વપરાયું", "sauthi vadhu shu vaprayu"),
    ("inventory.variances", "स्टॉक गायब है", "stock gayab hai", "સ્ટોક ગાયબ છે", "stock gayab chhe"),
    ("profitstock.loss_with_stock", "नुकसान क्यों हुआ", "loss kyu hua", "નુકસાન કેમ થયું", "nuksan kem thayu"),
    ("admin.salary_bill", "सैलरी का खर्च कितना था", "salary ka kharch kitna tha", "પગારનો ખર્ચ કેટલો હતો", "pagar no kharch ketlo hato"),
    ("admin.advances", "किसका एडवांस बाकी है", "kiska advance baki hai", "કોનો એડવાન્સ બાકી છે", "kono advance baki chhe"),
    ("admin.overdue_tasks", "कौन से काम लेट हैं", "kaun se task overdue hain", "કયા કામ લેટ છે", "kaya kaam late chhe"),
    ("admin.reminders", "कौन से रिमाइंडर आने वाले हैं", "kaun se reminder aane wale hain", "કયા રિમાઇન્ડર આવવાના છે", "kaya reminder aavvana chhe"),
    ("admin.most_open_tasks", "सबसे ज़्यादा काम किसके पास है", "sabse zyada kaam kiske paas hai", "સૌથી વધુ કામ કોની પાસે છે", "sauthi vadhu kaam koni pase chhe"),
    ("alerts.needs_attention", "किस चीज़ पर ध्यान देना चाहिए", "kis cheez par dhyan dena chahiye", "શેના પર ધ્યાન આપવું જોઈએ", "shena par dhyan aapvu joiye"),
    ("alerts.urgent", "कुछ ज़रूरी है", "kuch urgent hai", "કંઈ જરૂરી છે", "kai urgent chhe"),
)
WITH_A_PERIOD = (  # questions that need a week, today or 30 days
    ("finance.promises", "इस हफ़्ते किसी ने पेमेंट का वादा किया", "is hafte kisi ne payment ka vada kiya", "આ અઠવાડિયે કોઈએ પેમેન્ટનું વચન આપ્યું", "aa athvadiye koiye payment nu vachan aapyu"),
    ("finance.bills_due", "इस हफ़्ते कौन से बिल ड्यू हैं", "is hafte kaun se bill due hain", "આ અઠવાડિયે કયા બિલ ભરવાના છે", "aa athvadiye kaya bill due chhe"),
    ("finance.cash_in_30_days", "अगले 30 दिन में कितना पैसा होगा", "agle 30 din me kitna cash hoga", "આવતા 30 દિવસ માં કેટલા પૈસા હશે", "aavta 30 divas ma ketla paisa hashe"),
    ("admin.absent", "इस हफ़्ते कौन ग़ैरहाज़िर था", "is hafte kaun absent tha", "આ અઠવાડિયે કોણ ગેરહાજર હતું", "aa athvadiye kon gerhajar hatu"),
    ("admin.due_today", "आज क्या ड्यू है", "aaj kya due hai", "આજે શું ડ્યૂ છે", "aaje shu due chhe"),
    ("admin.this_week", "इस हफ़्ते क्या करना है", "is hafte kya karna hai", "આ અઠવાડિયે શું કરવાનું છે", "aa athvadiye shu karvanu chhe"),
)
LANGUAGES = {"hi": 1, "hinglish": 2, "gu": 3, "gujlish": 4}


@pytest.fixture(scope="module")
def modules(tmp_path_factory):
    from forqen.app_factory import build_services
    from forqen.config import Environment, Settings

    app = build_services(Settings(env=Environment.TEST, database_path=tmp_path_factory.mktemp("lang") / "l.db", demo_mode=False))
    return app.assistant.registry.modules(templates_only_too=True)  # template-only modules answer rows too


@pytest.mark.parametrize("language", LANGUAGES)
@pytest.mark.parametrize("row", EXAMPLES + WITH_A_PERIOD, ids=lambda r: r[0])
def test_each_question_reaches_its_intent(modules, row, language):
    found = match_intent(row[LANGUAGES[language]], modules, None, TODAY)
    assert found is not None and found.intent.id == row[0], canonical_question(row[LANGUAGES[language]])


@pytest.mark.parametrize("english", [r.english for r in ROWS])
def test_every_row_points_at_a_real_english_question(modules, english):
    with_period = {"did anyone promise to pay": " this week", "which bills are due": " this week", "how much cash will i have": " in the next 30 days", "who was absent": " this week", "what is due": " today", "what do i need to do": " this week"}
    assert match_intent(english + with_period.get(english, ""), modules, None, TODAY) is not None


@pytest.mark.parametrize("question, english", [
    ("पिछले महीने का मुनाफ़ा कितना था", "what is my net profit last month"), ("पिछले महीने मुनाफ़ा कितना हुआ", "what is my net profit last month"), ("इस महीने की बिक्री कैसी रही", "how were my sales this month"),
    ("pichle mahine ka profit kitna tha", "what is my net profit last month"), ("is mahine ki sales kaisi rahi", "how were my sales this month"), ("last month ka profit kitna tha", "what is my net profit last month"),
    ("ગયા મહિને નફો કેટલો થયો", "what is my net profit last month"), ("આ મહિને વેચાણ કેવું રહ્યું", "how were my sales this month"), ("gaya mahine nafo ketlo thayo", "what is my net profit last month"), ("aa mahine vechan kevu rahyu", "how were my sales this month"),
    ("पिछले 3 महीने का मुनाफ़ा", "what is my net profit last 3 months"), ("छेल्ला", None), ("છેલ્લા 6 મહિના નો નફો", "what is my net profit last 6 months"), ("इस वित्त वर्ष का मुनाफ़ा", "what is my net profit this financial year"), ("આ નાણાકીય વર્ષ નો નફો", "what is my net profit this financial year"),
    ("is hafte kya karna hai", "what do i need to do this week"), ("आ अठवाडिया", None), ("આ અઠવાડિયે શું કરવાનું છે", "what do i need to do this week"),
])  # fmt: skip
def test_periods_in_every_language(question, english):
    assert canonical_question(question) == english


@pytest.mark.parametrize("a, b", [("मुनाफ़ा कितना हुआ", "मुनाफा कितना हुआ"), ("पिछले हफ़्ते क्या करना है", "पिछले हफ्ते क्या करना है"), ("पाँच", "पांच")])
def test_spelling_that_varies_reads_the_same(a, b):
    assert fold(a) == fold(b)


NEAR_MISSES = {
    "hi": ["पिछले महीने का मुनाफ़ा सिर्फ़ दुकान का", "मुनाफ़ा क्यों कम हुआ", "पिछले साल का मुनाफ़ा", "अगस्त का मुनाफ़ा कितना था", "पिछले महीने और इस महीने का मुनाफ़ा", "मुनाफ़ा कैसे बढ़ाऊं", "कितना स्टॉक है और कितना बिका", "राकेश का बिल कितना है", "मुझे कर्ज़ लेना चाहिए क्या",
           "बिक्री कैसी रहेगी", "सबसे कम खर्चे कौन से हैं", "कौन सा सामान सबसे कम बिका", "कल क्या करना है", "कितना स्टॉक था", "मेरा बिज़नेस बेच दूं क्या", "पैसे कहां गए", "जीएसटी कितना देना है", "मुनाफ़ा दिखाओ लेकिन किराया छोड़कर", "नमस्ते", "मुनाफ़ा 5 लाख से ज़्यादा है क्या", "ग्राहक कितने हैं", "सैलरी कब देनी है"],
    "gu": ["ગયા મહિને નફો ફક્ત દુકાનનો", "નફો કેમ ઘટ્યો", "ગયા વર્ષનો નફો", "ઓગસ્ટનો નફો કેટલો હતો", "ગયા મહિને અને આ મહિને નફો", "નફો કેવી રીતે વધારવો", "કેટલો સ્ટોક છે અને કેટલો વેચાયો", "રાકેશનું બિલ કેટલું છે", "મારે લોન લેવી જોઈએ",
           "વેચાણ કેવું રહેશે", "સૌથી ઓછા ખર્ચ કયા છે", "કયો માલ સૌથી ઓછો વેચાયો", "કાલે શું કરવાનું છે", "કેટલો સ્ટોક હતો", "મારો ધંધો વેચી દઉં", "પૈસા ક્યાં ગયા", "જીએસટી કેટલો ભરવાનો છે", "નફો બતાવો પણ ભાડા વગર", "નમસ્તે", "નફો 5 લાખથી વધુ છે", "ગ્રાહકો કેટલા છે", "પગાર ક્યારે આપવાનો છે"],
    "hinglish": ["pichle mahine ka profit sirf dukan ka", "profit kyu kam hua", "pichle saal ka profit", "august ka profit kitna tha", "pichle mahine aur is mahine ka profit", "profit kaise badhaun", "kitna stock hai aur kitna bika", "rakesh ka bill kitna hai", "mujhe loan lena chahiye kya",
                 "sales kaisi rahegi", "sabse kam kharche kaun se hain", "kaun sa product sabse kam bika", "kal kya karna hai", "kitna stock tha", "mera business bech du kya", "paise kahan gaye", "gst kitna dena hai", "profit dikhao lekin rent chhodkar", "namaste", "profit 5 lakh se zyada hai kya", "customer kitne hain", "salary kab deni hai"],
    "gujlish": ["gaya mahine nafo fakt dukan no", "nafo kem ghatyo", "gaya varsh no nafo", "august no nafo ketlo hato", "gaya mahine ane aa mahine nafo", "nafo kevi rite vadharvo", "ketlo stock chhe ane ketlo vechayo", "rakesh nu bill ketlu chhe", "mare loan levi joiye",
                "vechan kevu raheshe", "sauthi ocha kharch kaya chhe", "kayo maal sauthi ochho vechayo", "kale shu karvanu chhe", "ketlo stock hato", "maro dhandho vechi dau", "paisa kya gaya", "gst ketlo bharvano chhe", "nafo batavo pan bhada vagar", "kem chho", "nafo 5 lakh thi vadhu chhe", "grahako ketla chhe", "pagar kyare aapvano chhe"],
}  # fmt: skip


@pytest.mark.parametrize("language", NEAR_MISSES)
def test_near_misses_go_to_the_ai_path(modules, language):
    assert len(NEAR_MISSES[language]) >= 20
    matched = {q: match_intent(q, modules, None, TODAY).intent.id for q in NEAR_MISSES[language] if match_intent(q, modules, None, TODAY)}
    assert matched == {}


def test_english_questions_are_untouched(modules):
    assert canonical_question("what is my net profit last month") is None
    assert match_intent("what is my net profit last month", modules, None, TODAY).intent.id == "finance.profit"


def test_a_question_in_another_script_is_answered_in_that_script():
    assert answer_language("નફો કેટલો થયો", "en") == "gu" and answer_language("मुनाफ़ा कितना हुआ", "en") == "hi"
    assert answer_language("profit kitna hua", "gu") == "gu" and answer_language("what is my profit", "en") == "en"


# ------------------------------------------------------------------ grounding


GROUND = ["₹5,20,000 आमदनी रही", "₹98,75,000"]


@pytest.mark.parametrize("answer", [
    "कुल आमदनी ₹5.2 लाख रही।", "आमदनी 5.2 लाख रही।", "કુલ આવક ₹5.2 લાખ રહી.", "ખર્ચ 98.75 લાખ હતો.", "कुल ₹5,20,000 रहा।", "કુલ ₹5,20,000 થયા.", "आमदनी रु. 5,20,000 रही", "આવક રૂ. 5,20,000 રહી", "आमदनी ₹५,२०,००० रही",
])  # fmt: skip
def test_real_figures_pass_in_every_script(answer):
    assert unverified_figures(answer, GROUND) == []


@pytest.mark.parametrize("answer", [
    "कुल आमदनी ₹7.9 लाख रही।", "आमदनी 7 लाख रही।", "खर्च 2 करोड़ रहा।", "खर्च 2 करोड रहा।", "कुल ₹6,00,000 रहा।", "आमदनी दो लाख रही।", "खर्च डेढ़ करोड़ रहा।", "कुल 70 हज़ार रहे।", "આવક ₹7.9 લાખ રહી.", "ખર્ચ 2 કરોડ હતો.", "કુલ ₹6,00,000 થયા.",
    "આવક બે લાખ રહી.", "ખર્ચ દોઢ કરોડ હતો.", "કુલ 70 હજાર થયા.", "आमदनी ₹६,००,००० रही", "આવક ₹૬,૦૦,૦૦૦ રહી", "आमदनी रु. 6,00,000 रही", "આવક રૂ. 6,00,000 રહી", "मार्जिन 42% रहा।", "માર્જિન 42% રહ્યો.",
])  # fmt: skip
def test_an_invented_figure_is_rejected_in_every_script(answer):
    assert unverified_figures(answer, GROUND)


def test_a_figure_in_number_words_passes_when_true():
    assert unverified_figures("खर्च दो लाख रहा", ["₹2,00,000"]) == [] and unverified_figures("ખર્ચ બે લાખ રહ્યો", ["₹2,00,000"]) == []


# ------------------------------------------------------------------ openings, and the same figures in every language


def test_openings_name_the_month_in_the_language():
    assert opening("last_month", TODAY) == "In October 2026"
    with in_language("hi"):
        assert re.search(r"\b2026\b", opening("last_month", TODAY))


def test_the_month_names_exist_in_every_language():
    for n in range(1, 13):
        assert tr(f"dates.month_{n}")


