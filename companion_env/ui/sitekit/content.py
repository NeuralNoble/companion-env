"""Copy for a business website, generated from the library entry so any business gets a believable site.

Only *presentation* is invented (headlines, generic service blurbs, FAQs, puffery stats, testimonials with initials).
Facts a task could rely on come from the data and nowhere else: contact email, phone, address, hours, reply time,
prices / turnaround / founding year / founder named in ``website.about``. No people other than a founder named in
``about`` are ever listed, and no extra email addresses are shown, so a site never leaks a task's hidden contact.

Optional overrides in ``website``: ``tagline``, ``services: [{name, text?, price?, time?}]``, ``faq: [{q, a}]``,
``topics: [str]``, ``founded``, ``theme`` (see ``theme.py``)."""

from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass, field
from datetime import date, timedelta


def _h(*key) -> int:
    return int(hashlib.sha256("|".join(map(str, key)).encode()).hexdigest()[:12], 16)


def slug(text: str) -> str:
    return re.sub(r"[^a-z0-9]+", "-", text.lower().replace("&", "and")).strip("-")


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def kind_of(btype: str) -> str:
    t = (btype or "").lower()
    for k, words in (("personal", ("personal", "blog", "portfolio")), ("legal", ("legal", "law", "notary")),
                     ("repair", ("repair", "service_centre", "service_center", "technician")),
                     ("courier", ("courier", "logistic", "parcel", "shipping")),
                     ("clinic", ("clinic", "dental", "doctor", "hospital", "medical", "pharma", "diagnostic"))):
        if any(w in t for w in words):
            return k
    return "general"


# -- per-kind copy ---------------------------------------------------------------------------------------------

KITS = {
    "legal": {
        "eyebrow": "Online legal services",
        "headlines": ["Legal help without the runaround.", "Legal paperwork, handled by real lawyers.",
                      "Your legal work, done properly and explained simply.", "Know your rights. We'll handle the paperwork.",
                      "Lawyers on your side, without the waiting room."],
        "lede": "Notices, agreements and complaints drafted by verified advocates, with updates at every step.",
        "cta": "Explore services",
        "cta2": "Talk to our team",
        "services": ["Legal notice", "Rent agreement", "Consumer complaint", "Affidavit"],
        "includes": ["Drafted by a verified advocate", "Changes until you're happy with the draft",
                     "Final copy sent by email"],
        "steps": [("Tell us what you need", "Pick a service and share the details in a short form."),
                  ("A lawyer drafts it", "A verified advocate prepares your document and checks every detail."),
                  ("Review and receive", "Read the draft, ask for changes, and get the final copy by email.")],
        "why": [("Verified advocates", "Every lawyer on our panel is enrolled with a State Bar Council."),
                ("Fixed fees", "You see the full fee before you pay. No surprise charges."),
                ("Private and secure", "Your documents are shared only with the advocate on your file.")],
        "stats": ["customers helped", "verified advocates", "cities served"],
        "team": [("Advocates", "Experienced lawyers who draft, review and sign off every document."),
                 ("Drafting desk", "Paralegals who prepare first drafts and keep files moving."),
                 ("Customer support", "The team that answers your emails and messages.")],
        "values": [("Plain language", "We explain the law the way you'd explain it to a friend."),
                   ("Accountability", "Every file has an owner, and every customer gets an answer."),
                   ("Access for all", "Good legal help shouldn't depend on who you know.")],
        "topics": ["Order status or delay", "Refund or cancellation", "Start a new service", "Payments and invoices",
                   "Feedback or complaint", "Something else"],
        "newsletter": ("Practical legal tips, once a month",
                       "Short guides on tenancy, consumer rights and paperwork. No spam, unsubscribe any time."),
        "disclaimer": "{name} is not a law firm. Legal services are provided by independent advocates.",
        "testimonials": [("Got my rent agreement sorted without visiting a single office.", "Priya S.", "Pune"),
                         ("The lawyer explained my options patiently and the notice was spot on.", "Arjun M.", "Bengaluru"),
                         ("Clear pricing and a well-drafted complaint. Would use again.", "Farah K.", "Hyderabad"),
                         ("Simple process, and they answered every question I had.", "Vikram R.", "Jaipur"),
                         ("Much easier than finding a lawyer on my own.", "Sneha D.", "Kolkata")],
        "art": "legal",
        "faq": [
            ("Orders and delivery", [
                ("How do I check the status of my order?",
                 "Write to us from the contact page with your order number, or email {email}. We usually reply {reply}."),
                ("Can I talk to the lawyer working on my file?",
                 "Lawyers work through our support team. Send us your order number and your question and we'll pass it on."),
                ("What if I need changes to my draft?",
                 "Reply to the email with your draft and list the changes you need. Your advocate will revise it."),
            ]),
            ("Payments and refunds", [
                ("Which payment methods do you accept?", "UPI, credit and debit cards, and net banking."),
                ("Do you offer refunds?",
                 "Refunds are handled case by case. Write to us with your order number and the reason, and our team will get back to you."),
            ]),
            ("Documents and privacy", [
                ("What documents do I need to share?",
                 "It depends on the service. We'll tell you exactly what's needed after you place your order."),
                ("Is my information kept private?",
                 "Yes. Your documents are shared only with the advocate handling your file and are never sold or published."),
            ]),
        ],
    },
    "repair": {
        "eyebrow": "Repairs you can trust",
        "headlines": ["Fixed right, the first time.", "Repairs done properly, at a fair price.",
                      "Broken today, working tomorrow."],
        "lede": "Trained technicians, genuine parts and a quote you approve before any work starts.",
        "cta": "See what we repair",
        "cta2": "Book a repair",
        "services": ["Laptop repair", "Phone repair", "Screen replacement", "Battery replacement"],
        "includes": ["Diagnosis before any work starts", "You approve the quote first", "Trained technicians"],
        "steps": [("Tell us what's wrong", "Describe the problem or bring the device in."),
                  ("Get a quote", "We diagnose it and share the cost before we start."),
                  ("Pick it up", "We'll let you know as soon as it's ready.")],
        "why": [("Honest quotes", "You approve the price before we touch your device."),
                ("Skilled technicians", "Years of hands-on experience with all major brands."),
                ("Quality parts", "We use genuine or high-grade replacement parts.")],
        "stats": ["repairs completed", "happy customers", "brands serviced"],
        "team": [("Technicians", "Certified technicians who diagnose and repair every device."),
                 ("Front desk", "The people who take bookings and keep you updated."),
                 ("Parts team", "They source the right part, fast.")],
        "values": [("Honesty", "If it isn't worth repairing, we'll tell you."),
                   ("Craft", "We take pride in careful, tidy work."),
                   ("Respect for your time", "Clear timelines and quick updates.")],
        "topics": ["Repair status", "Book a repair", "Quote or pricing", "Warranty claim", "Billing", "Something else"],
        "newsletter": ("Device care tips and seasonal offers", "A short email now and then. Unsubscribe any time."),
        "disclaimer": "",
        "testimonials": [("My laptop was back in two days and works like new.", "Rahul T.", "New Delhi"),
                         ("They told me the cost upfront and stuck to it.", "Meenakshi P.", "Gurugram"),
                         ("Friendly staff and quick service.", "Imran A.", "Noida"),
                         ("Saved my phone after a nasty fall. Recommended.", "Ritika J.", "New Delhi"),
                         ("Honest advice, no upselling.", "Karan B.", "Faridabad")],
        "art": "repair",
        "faq": [
            ("Repairs", [
                ("How do I check the status of my repair?",
                 "Send us a message from the contact page with your job or reference number, or email {email}. We usually reply {reply}."),
                ("How long does a repair take?", "Most repairs are done within a few days. We'll give you a timeline with your quote."),
            ]),
            ("Pricing and payments", [
                ("Do you charge for diagnosis?", "We'll tell you about any inspection charge before we start."),
                ("How can I pay?", "Cash, UPI and cards are accepted."),
            ]),
        ],
    },
    "courier": {
        "eyebrow": "Courier and parcel delivery",
        "headlines": ["Send anything, anywhere in the city.", "Parcels picked up and delivered, fast.",
                      "Deliveries you don't have to chase."],
        "lede": "Doorstep pickup, careful handling and delivery you can count on.",
        "cta": "See our services",
        "cta2": "Get in touch",
        "services": ["Same-day delivery", "Document courier", "Parcel delivery", "Business shipping"],
        "includes": ["Doorstep pickup", "Tracking for every parcel", "Proof of delivery"],
        "steps": [("Book a pickup", "Tell us what you're sending and where."),
                  ("We collect it", "A delivery partner picks it up from your door."),
                  ("Delivered", "Your parcel reaches its destination, with proof of delivery.")],
        "why": [("Reliable", "Thousands of parcels delivered every week."),
                ("Careful handling", "Packed and handled with care."),
                ("Fair pricing", "Simple rates by weight and distance.")],
        "stats": ["parcels delivered", "business customers", "pin codes served"],
        "team": [("Delivery partners", "The riders who pick up and deliver your parcels."),
                 ("Hub team", "Sorting and dispatch, around the clock."),
                 ("Customer care", "Help with bookings, tracking and claims.")],
        "values": [("Reliability", "We do what we say we'll do."), ("Care", "Every parcel matters to someone."),
                   ("Transparency", "Clear rates and honest updates.")],
        "topics": ["Track a parcel", "Delayed or missing parcel", "Book a pickup", "Refund or claim", "Something else"],
        "newsletter": ("Shipping tips and offers", "Occasional updates for regular senders. Unsubscribe any time."),
        "disclaimer": "",
        "testimonials": [("Picked up within the hour and delivered the same day.", "Anil K.", "New Delhi"),
                         ("Our go-to courier for office documents.", "Shreya V.", "Gurugram"),
                         ("Good service and polite riders.", "Dev S.", "Noida")],
        "art": "courier",
        "faq": [
            ("Deliveries", [
                ("Where is my parcel?",
                 "Send us your tracking or reference number from the contact page, or email {email}. We usually reply {reply}."),
                ("What can't I send?", "Cash, jewellery, liquids and anything illegal or hazardous."),
            ]),
            ("Claims", [("My parcel is damaged or missing. What now?",
                         "Write to us with the reference number and photos if you have them. We'll look into it.")]),
        ],
    },
    "clinic": {
        "eyebrow": "Care close to home",
        "headlines": ["Good care starts with listening.", "Your health, in caring hands.",
                      "Doctors who take the time to explain."],
        "lede": "Experienced doctors, modern equipment and appointments that run on time.",
        "cta": "Our treatments",
        "cta2": "Book an appointment",
        "services": ["General consultation", "Dental care", "Diagnostics", "Follow-up visits"],
        "includes": ["Experienced doctors", "Clear treatment plans", "Reports shared by email"],
        "steps": [("Book a visit", "Choose a time that suits you."),
                  ("Meet the doctor", "A thorough consultation, without the rush."),
                  ("Follow up", "Reports and advice, shared with you.")],
        "why": [("Experienced doctors", "Qualified, registered practitioners."), ("Modern clinic", "Clean, well-equipped rooms."),
                ("On time", "We respect your appointment time.")],
        "stats": ["patients treated", "years of care", "specialists"],
        "team": [("Doctors", "Registered practitioners across specialities."), ("Nurses", "Caring, experienced staff."),
                 ("Front desk", "Appointments, reports and billing.")],
        "values": [("Compassion", "Every patient is treated with respect."), ("Clarity", "We explain every step."),
                   ("Safety", "Strict hygiene and safety standards.")],
        "topics": ["Book an appointment", "Reports and prescriptions", "Billing and insurance", "Feedback", "Something else"],
        "newsletter": ("Health tips from our doctors", "A monthly note on staying healthy. Unsubscribe any time."),
        "disclaimer": "In an emergency, call 112 or go to the nearest hospital.",
        "testimonials": [("The doctor listened and explained everything clearly.", "Nisha G.", "New Delhi"),
                         ("Clean clinic and very friendly staff.", "Rohit L.", "Gurugram"),
                         ("Appointments actually start on time here.", "Ayesha F.", "Noida")],
        "art": "clinic",
        "faq": [
            ("Appointments", [
                ("How do I book or change an appointment?",
                 "Call us or send a message from the contact page. We usually reply {reply}."),
                ("How do I get my reports?", "Reports are shared by email once ready, or you can collect them at the front desk."),
            ]),
        ],
    },
    "general": {
        "eyebrow": "Service you can count on",
        "headlines": ["Done well, done on time.", "Simple, honest service.", "We're here to help."],
        "lede": "A friendly team, clear pricing and updates at every step.",
        "cta": "Our services",
        "cta2": "Contact us",
        "services": ["Consultation", "Standard service", "Premium service"],
        "includes": ["Clear pricing before you pay", "Friendly support team", "Updates at every step"],
        "steps": [("Get in touch", "Tell us what you need."), ("We get to work", "Our team takes it from there."),
                  ("All done", "We'll let you know as soon as it's finished.")],
        "why": [("Experienced team", "Years of doing this well."), ("Clear pricing", "No hidden charges."),
                ("Real support", "Real people answer your messages.")],
        "stats": ["happy customers", "orders completed", "cities served"],
        "team": [("Our specialists", "The people who do the work."), ("Customer support", "Here to answer your questions."),
                 ("Operations", "Keeping everything on schedule.")],
        "values": [("Quality", "We do things properly."), ("Honesty", "Straight answers, always."),
                   ("Care", "We treat every customer like a neighbour.")],
        "topics": ["Order or booking status", "Refund or cancellation", "Billing", "Feedback", "Something else"],
        "newsletter": ("News and offers", "An occasional email with updates. Unsubscribe any time."),
        "disclaimer": "",
        "testimonials": [("Quick, friendly and professional.", "Sanjay P.", "New Delhi"),
                         ("They kept me updated the whole way.", "Divya N.", "Mumbai"),
                         ("Fair price and great service.", "Aman C.", "Chandigarh")],
        "art": "general",
        "faq": [
            ("Orders", [("How do I check on my order?",
                         "Send us a message from the contact page or email {email}. We usually reply {reply}."),
                        ("Can I cancel?", "Write to us as soon as possible and we'll do our best to help.")]),
        ],
    },
}

SERVICE_TEXT = [  # keyword -> blurb (first match)
    ("legal notice", "A lawyer-drafted notice to a landlord, employer, builder or company, sent on an advocate's letterhead."),
    ("rent agreement", "Drafted to your terms, printed on stamp paper and ready to sign."),
    ("consumer complaint", "We draft your complaint to the right consumer commission and keep you posted."),
    ("affidavit", "Name change, address proof and other affidavits, drafted and notarised."),
    ("consult", "A call with a verified lawyer to understand your options."),
    ("laptop", "Screens, keyboards, batteries and board-level faults for all major brands."),
    ("phone", "Screen and battery replacement, charging ports and water damage."),
    ("screen", "Cracked or flickering screens replaced with quality panels."),
    ("battery", "Weak batteries swapped so your device lasts the day again."),
    ("washing machine", "Drum, motor and drainage problems fixed at your home."),
    ("fridge", "Cooling problems, gas refills and compressor repairs at your home."),
    ("courier", "Same-day and next-day delivery for documents and parcels across the city."),
    ("parcel", "Doorstep pickup, careful handling and tracking for every parcel."),
    ("same-day", "Booked before noon, delivered by evening within city limits."),
    ("document", "Fast, secure delivery for letters, contracts and paperwork."),
    ("dental", "Check-ups, cleaning, fillings and more."),
]
ICONS = [("notice", "doc"), ("agreement", "home"), ("complaint", "shield"), ("affidavit", "stamp"), ("consult", "chat"),
         ("laptop", "laptop"), ("phone", "phone"), ("screen", "phone"), ("battery", "bolt"), ("washing", "wrench"),
         ("fridge", "wrench"), ("courier", "truck"), ("parcel", "box"), ("same-day", "clock"), ("document", "doc"),
         ("delivery", "truck"), ("express", "bolt")]

STOP_SERVICE = re.compile(r"\b(lawyer|advocate|official|website|online|and more)\b", re.I)
HEAD_NOUNS = ("repairs", "repair", "services", "service", "servicing", "installation", "delivery", "deliveries",
              "cleaning", "consultations")


def _singular(phrase: str) -> str:
    words = phrase.split()
    last = words[-1]
    if len(last) > 3 and last.endswith("s") and not last.endswith(("ss", "us", "ies")) and last.lower() not in ("services",):
        words[-1] = last[:-1]
    return " ".join(words)


def _sentences(text: str) -> list[str]:
    return [s.strip() for s in re.split(r"(?<=[.!?])\s+", text or "") if s.strip()]


def parse_about(about: str, name: str) -> dict:
    """Facts stated in ``website.about``: services listed, turnaround promise, priced add-ons, year, founder."""
    out: dict = {"services": [], "promise": None, "addons": [], "year": None, "founder": None}
    text = (about or "").strip()
    if m := re.search(r"[Ff]ounded by ([A-Z][a-z]+(?: [A-Z][a-z]+){1,2})", text):
        out["founder"] = m.group(1)
    if m := re.search(r"\b(?:since|founded in|in|est\.?)\s+((?:19|20)\d{2})\b", text):
        out["year"] = int(m.group(1))
    sents = _sentences(text)
    for s in sents[1:]:
        if "₹" in s:
            price = re.search(r"₹\s?[\d,]+", s)
            hours = re.search(r"\((\d+)\s*h\)", s)
            label = "Express delivery" if "express" in s.lower() else "Priority service"
            out["addons"].append({"name": label, "price": price.group(0).replace(" ", "") if price else None,
                                  "time": f"in {hours.group(1)} hours" if hours else None, "text": s})
    if not sents:
        return out
    first = sents[0].rstrip(".")
    for sep in (" - ", " – ", " — "):
        head, found, rest = first.partition(sep)
        if found and len(head.split()) <= 4:
            first = rest
            break
    if ":" in first:
        first = first.split(":", 1)[1]
    parts = [p.strip() for p in first.split(",")]
    items: list[str] = []
    for p in parts:
        if re.search(r"\b(delivered|ready|done|completed)\b.*\d", p, re.I):
            out["promise"] = cap(p.strip())
            continue
        p = re.sub(r"\s+since\s+\d{4}$", "", p)
        p = re.sub(r"\s+(?:in|at|across)\s+[A-Z][\w ]*$", "", p)
        if re.search(r"\d", p):
            continue
        p = STOP_SERVICE.sub("", p).strip()
        sub = [s.strip() for s in re.split(r"\s+and\s+|\s*&\s*", p) if s.strip()]
        if len(sub) > 1:
            head = sub[-1].split()[-1].lower()
            if head in HEAD_NOUNS and len(sub[-1].split()) > 1:
                sub = [s if s.lower().endswith(head) else f"{s} {head}" for s in sub]
        items += sub
    items = [i for i in items if 1 <= len(i.split()) <= 4 and name.lower() not in i.lower()]
    out["services"] = [cap(_singular(i.lower())) for i in items][:6]
    return out


def hours_label(hours) -> str:
    def fmt(t: str) -> str:
        h, m = (int(x) for x in t.split(":"))
        suffix = "AM" if h < 12 else "PM"
        h12 = h % 12 or 12
        return f"{h12}:{m:02d} {suffix}"

    wins = [w for w in (hours or []) if w and len(w) == 2]
    if not wins:
        return ""
    if len(wins) == 1 and wins[0][0] == "00:00" and wins[0][1] >= "23:59":
        return "Open 24 hours, every day"
    return "Open daily, " + ", ".join(f"{fmt(a)} – {fmt(b)}" for a, b in wins)


def _icon_for(name: str) -> str:
    low = name.lower()
    return next((ic for kw, ic in ICONS if kw in low), "spark")


def _service_text(name: str, fallback: str) -> str:
    low = name.lower()
    return next((t for kw, t in SERVICE_TEXT if kw in low), fallback)


def _fmt_count(n: int) -> str:
    return f"{n:,}+"


@dataclass
class SiteContent:
    kind: str
    name: str
    host: str
    eyebrow: str
    headline: str
    lede: str
    about: str
    cta: str
    cta2: str
    services: list[dict]
    addons: list[dict]
    promise: str | None
    year: int | None
    founder: str | None
    steps: list
    why: list
    stats: list[tuple[str, str]]
    rating: str
    reviews: str
    testimonials: list
    team: list
    values: list
    faq: list
    topics: list[str]
    newsletter: tuple[str, str]
    disclaimer: str
    art: str
    email: str
    phone: str
    address: str | None
    online: bool
    hours: str
    reply: str
    reply_via: str
    contact_note: str
    form: bool
    area: str
    role: str = ""
    posts: list[dict] = field(default_factory=list)


PERSONAL_POSTS = {
    "legal": [
        ("Access to justice is a product problem",
         "Most people never get legal help because the process is slow and opaque. Software can fix more of that than you'd think.",
         ["When we started, the hardest part of getting a simple legal notice wasn't the law. It was finding a lawyer, "
          "understanding the fee and knowing what happens next.",
          "Most of that is a product problem: clear prices, honest timelines and someone who answers when you write.",
          "We haven't solved it yet. But every month we get a little closer."]),
        ("What tenants should know before sending a legal notice",
         "A short checklist on deposits, notice periods and the records worth keeping.",
         ["Keep a copy of your rent agreement, your rent receipts and any messages about the deposit.",
          "Write down the dates: when you moved out, when you handed over the keys and when you asked for the deposit.",
          "A notice works best when it is specific: the amount, the reason and a clear deadline."]),
        ("Why we publish our prices",
         "Legal fees shouldn't be a mystery. Here's how we think about pricing.",
         ["Most people we speak to have one question before any other: how much will this cost?",
          "So we show a fixed fee for every service before you pay, and we explain what it includes.",
          "It keeps us honest, and it saves everyone a phone call."]),
        ("Hiring lawyers who like technology",
         "Building a team that is equal parts legal craft and product sense.",
         ["The best people we've hired care about the customer's experience as much as the quality of the draft.",
          "They write clearly, reply quickly and aren't afraid of a checklist.",
          "If that sounds like you, I'd love to hear from you."]),
    ],
    "general": [
        ("On building a company slowly", "Why we chose steady growth over a sprint.",
         ["Growing slowly gave us time to listen to customers.", "It also meant fewer mistakes we couldn't undo.",
          "I don't think it's the only way, but it has been the right one for us."]),
        ("What I got wrong in year one", "A few honest lessons from the early days.",
         ["I hired too late and wrote too few things down.", "I also underestimated how much customers value a quick reply.",
          "We fixed some of it. The rest is a work in progress."]),
        ("Books I keep rereading", "A short list, with notes.",
         ["A handful of books I return to every year, mostly about people and patience.",
          "None of them are about business, which is probably the point.", "Recommendations are always welcome."]),
    ],
}


def personal_name(name: str) -> str:
    return re.sub(r"\s*\(.*?\)\s*", " ", name).strip()


def build(business: dict, today: date) -> SiteContent:
    site = business.get("website") or {}
    kind = kind_of(business.get("type") or "")
    kit = KITS["general" if kind == "personal" else kind]
    name = personal_name(business["name"]) if kind == "personal" else business["name"]
    about = (site.get("about") or "").strip()
    facts = parse_about(about, business["name"])
    key = (business["id"], business["name"])

    # services: explicit > stated in about > keywords > kind defaults
    services: list[dict] = []
    for s in site.get("services") or []:
        s = {"name": s} if isinstance(s, str) else dict(s)
        services.append(s)
    if not services:
        names = list(facts["services"])
        for kw in site.get("keywords") or []:
            kw_l = kw.lower()
            if any(kw_l in n.lower() or n.lower() in kw_l for n in names) or kw_l in business["name"].lower():
                continue
            if any(kw_l == d.lower() or d.lower().startswith(kw_l) for d in kit["services"]):
                names.append(next(d for d in kit["services"] if d.lower() == kw_l or d.lower().startswith(kw_l)))
        for d in kit["services"]:  # only when the data names fewer than two services
            if len(names) >= (2 if facts["services"] else 3):
                break
            if not any(d.lower().split()[0] in n.lower() for n in names):
                names.append(d)
        seen: set[str] = set()
        services = [{"name": n} for n in names if not (n.lower() in seen or seen.add(n.lower()))]
    fallback = "Tell us what you need and our team will take it from there."
    for s in services:
        s.setdefault("text", _service_text(s["name"], fallback))
        s["slug"] = slug(s["name"])
        s["icon"] = _icon_for(s["name"])
        s.setdefault("time", facts["promise"])
        s.setdefault("price", None)

    hl = kit["headlines"]
    headline = site.get("tagline") or hl[_h("headline", *key) % len(hl)]
    first = _sentences(about)[0] if about else ""
    lede = kit["lede"]
    if facts["services"]:
        listed = ", ".join(s.lower() for s in facts["services"][:-1])
        listed = f"{listed} and {facts['services'][-1].lower()}" if listed else facts["services"][0].lower()
        lede = f"{cap(listed)}, handled end to end by people who know what they're doing."
        if facts["promise"]:
            lede = f"{cap(listed)}. {facts['promise']}."

    stats_units = kit["stats"]
    big = [12000, 18000, 25000, 40000, 65000, 90000][_h("big", *key) % 6]
    mid = [40, 75, 120, 250, 400][_h("mid", *key) % 5]
    small = [12, 25, 40, 80, 150][_h("small", *key) % 5]
    stats = [(_fmt_count(big), stats_units[0]), (_fmt_count(mid), stats_units[1]), (_fmt_count(small), stats_units[2])]
    if facts["year"]:
        stats.append((str(facts["year"]), "founded" if facts["year"] >= 2015 else "serving customers since"))
    rating = f"{4.3 + (_h('rating', *key) % 6) / 10:.1f}"
    reviews = _fmt_count([1200, 2400, 3800, 5600, 8200, 11000][_h("reviews", *key) % 6])
    pool = kit["testimonials"]
    start = _h("quotes", *key) % len(pool)
    testimonials = [pool[(start + i) % len(pool)] for i in range(min(3, len(pool)))]

    email = (site.get("contact_email") or business.get("email") or "").strip()
    phone = (site.get("phone") or business.get("phone") or "").strip()
    area = (business.get("area") or "").strip()
    online = area.lower() in ("", "online")
    address = site.get("address") or (None if online else f"{area}, New Delhi")
    reply = site.get("response_time", "within 1-2 business days")
    faq = []
    for group, qas in (site.get("faq") and [("Frequently asked questions", [(x["q"], x["a"]) for x in site["faq"]])]) or kit["faq"]:
        faq.append((group, [(q, a.format(email=email or "us", reply=reply)) for q, a in qas]))

    content = SiteContent(
        kind=kind, name=name, host=site.get("host", ""), eyebrow=kit["eyebrow"], headline=headline, lede=lede,
        about=about, cta=kit["cta"], cta2=kit["cta2"], services=services, addons=facts["addons"],
        promise=facts["promise"], year=site.get("founded") or facts["year"], founder=facts["founder"],
        steps=kit["steps"], why=kit["why"], stats=stats, rating=rating, reviews=reviews, testimonials=testimonials,
        team=kit["team"], values=kit["values"], faq=faq, topics=list(site.get("topics") or kit["topics"]),
        newsletter=kit["newsletter"], disclaimer=kit["disclaimer"].format(name=name), art=kit["art"], email=email,
        phone=phone, address=address, online=online, hours=hours_label(business.get("hours")), reply=reply,
        reply_via=site.get("form_reply_via", "email"), contact_note=site.get("contact_note") or "",
        form=bool(site.get("form")), area=area,
    )
    if first and not content.lede:
        content.lede = first
    if kind == "personal":
        _personal(content, business, today)
    return content


def _personal(c: SiteContent, business: dict, today: date) -> None:
    about = c.about
    first = _sentences(about)[0].rstrip(".") if about else ""
    role = ""
    for sep in (" - ", " – ", " — "):
        if sep in first:
            role = first.split(sep, 1)[1]
            break
    c.role = cap(role) if role else ""
    c.headline = c.name
    topic = "legal" if re.search(r"justice|legal|law", about, re.I) else "general"
    posts = []
    for i, (title, teaser, body) in enumerate(PERSONAL_POSTS[topic]):
        when = today - timedelta(days=19 + 37 * i + _h("post", business["id"], i) % 9)
        posts.append({"title": title, "slug": slug(title), "teaser": teaser, "body": body, "date": f"{when:%-d %b %Y}"})
    c.posts = posts
    c.newsletter = ("Get new posts by email", "I write about once a month. No spam.")
