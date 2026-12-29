"""One month of invented company data as an Excel workbook, the way real exports look: several sheets, spelling mistakes,
repeated customers, missing tax numbers, a title above the headings. Also returns which rows are truly the same company.

    python scripts/make_sample_workbook.py            -> samples/SUTRA_sample_month.xlsx, SUTRA_sample_year.xlsx and SUTRA_template.xlsx
"""
from __future__ import annotations

import random
import re
import sys
from datetime import date, timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from backend.gstin_utils import corrupt_gstin, make_gstin, make_pan  # noqa: E402

FIRST, LAST = date(2026, 11, 1), date(2026, 11, 30)
PLACES = [("Bengaluru", "29", "Karnataka", ["560058", "560100", "560066", "560048"], 5), ("Pune", "27", "Maharashtra", ["411026", "411057", "411013"], 4), ("Chennai", "33", "Tamil Nadu", ["600032", "600096"], 3),
          ("Hyderabad", "36", "Telangana", ["500081", "500037"], 3), ("Mumbai", "27", "Maharashtra", ["400093", "400072"], 2), ("New Delhi", "07", "Delhi", ["110020", "110044"], 2), ("Gurugram", "06", "Haryana", ["122016", "122001"], 2),
          ("Noida", "09", "Uttar Pradesh", ["201301", "201309"], 2), ("Ahmedabad", "24", "Gujarat", ["380015", "382330"], 2), ("Coimbatore", "33", "Tamil Nadu", ["641014", "641021"], 2), ("Kochi", "32", "Kerala", ["682030"], 1),
          ("Jaipur", "08", "Rajasthan", ["302022"], 1), ("Kolkata", "19", "West Bengal", ["700091"], 1)]
CITY_SLIPS = {"Bengaluru": ["Bangalore", "Banglore", "Bengaluru", "BANGALORE"], "Hyderabad": ["Hyderabad", "Hydrabad"], "Chennai": ["Chennai", "Chenai"], "Gurugram": ["Gurgaon", "Gurugram"], "Ahmedabad": ["Ahmedabad", "Ahmadabad"],
              "Coimbatore": ["Coimbatore", "Coimbatoor"], "Pune": ["Pune", "Poona"], "New Delhi": ["New Delhi", "Delhi"]}
CATALOG = {  # code: name, category, price
    "JET-NANO": ("NVIDIA Jetson Orin Nano Developer Kit", "Edge AI", 49999), "JET-NX16": ("NVIDIA Jetson Orin NX 16GB Module", "Edge AI", 82500), "CORAL-USB": ("Google Coral USB Accelerator", "Edge AI", 9800),
    "RPI5-8GB": ("Raspberry Pi 5 8GB", "Development Boards", 9200), "ARD-UNO-R4": ("Arduino Uno R4 WiFi", "Development Boards", 2650), "ESP32-S3": ("ESP32-S3 Development Board", "Development Boards", 990),
    "SENSOR-37": ("37 in 1 Sensor Kit", "Sensors", 1450), "LIDAR-A1": ("RPLIDAR A1 360 Laser Scanner", "Sensors", 9900), "LIDAR-S2": ("RPLIDAR S2 Industrial Laser Scanner", "Sensors", 34500), "CAM-D435": ("Intel RealSense D435i Depth Camera", "Cameras", 38900),
    "CAM-HQ": ("Raspberry Pi High Quality Camera", "Cameras", 5400), "IMU-BNO": ("BNO055 9-Axis IMU Sensor", "Sensors", 2850), "MOTOR-BLDC": ("Brushless Drone Motor 2212 Pack of 4", "Motors and Drives", 2890), "ESC-30A": ("30A Brushless ESC Pack of 4", "Motors and Drives", 1980),
    "PROP-10": ("10 inch Propeller Pair Pack of 8", "Drone Parts", 640), "LIPO-5200": ("5200mAh 4S LiPo Battery", "Batteries", 4650), "FC-PIX": ("Pixhawk Flight Controller", "Drone Parts", 18900), "FRAME-F450": ("F450 Drone Frame", "Drone Parts", 1250),
    "SERVO-MG996": ("MG996R Metal Gear Servo", "Motors and Drives", 420), "STEP-N17": ("NEMA 17 Stepper Motor", "Motors and Drives", 780), "DRV-TMC": ("TMC2209 Stepper Driver", "Motors and Drives", 390), "ARM-6DOF": ("6-DOF Collaborative Robot Arm", "Robot Arms", 345000),
    "GRIP-2F": ("Two Finger Electric Gripper", "Robot Arms", 68000), "FILA-PLA": ("PLA Filament 1.75mm 1kg", "3D Printing", 890), "FILA-ABS": ("ABS Filament 1.75mm 1kg", "3D Printing", 960), "PRINT-FDM": ("Desktop FDM 3D Printer", "3D Printing", 42000),
    "SOLD-938": ("YIHUA 938D Soldering Station", "Tools", 11500), "AGV-WHEEL": ("Mecanum Wheel Set of 4", "Robot Parts", 5200), "MOTOR-HUB": ("Hub Motor with Encoder 250W", "Motors and Drives", 7400), "PCB-ASM": ("PCB Assembly Service", "Services", 28000)}
# What each kind of customer tends to buy, and what they buy together.
FIELDS = {
    "Drones and UAV": (["Agri Drones", "Aerotech", "Drone Works", "Skytech", "UAV Systems"], [["MOTOR-BLDC", "ESC-30A", "PROP-10"], ["FC-PIX", "FRAME-F450", "LIPO-5200"], ["PROP-10", "LIPO-5200"], ["JET-NANO", "CAM-HQ"]]),
    "Warehouse Robotics": (["Intralogistics", "Warehouse Robotics", "Mobile Robots", "AMR Labs"], [["JET-NX16", "LIDAR-S2", "CAM-D435"], ["MOTOR-HUB", "AGV-WHEEL"], ["LIDAR-A1", "IMU-BNO"], ["PCB-ASM"]]),
    "Factory Automation": (["Precision Automation", "Machine Vision", "Automation", "Mechatronics", "Controls"], [["ARM-6DOF", "GRIP-2F"], ["CAM-D435", "JET-NX16"], ["STEP-N17", "DRV-TMC"], ["PCB-ASM"]]),
    "Education": (["Institute of Technology", "Public School", "Engineering College", "International School", "Polytechnic"], [["ARD-UNO-R4", "SENSOR-37", "SERVO-MG996"], ["RPI5-8GB", "CAM-HQ"], ["SOLD-938"], ["PRINT-FDM", "FILA-PLA"], ["ESP32-S3", "SENSOR-37"]]),
    "Medical Devices": (["Surgical Robotics", "Medtech", "Healthcare Devices", "Biomedical"], [["JET-NX16", "CAM-D435"], ["STEP-N17", "DRV-TMC"], ["PCB-ASM"], ["IMU-BNO", "ESP32-S3"]]),
    "Product Design": (["Design Studio", "Prototyping", "Makerspace", "Product Labs"], [["PRINT-FDM", "FILA-PLA", "FILA-ABS"], ["ESP32-S3", "PCB-ASM"], ["RPI5-8GB", "CORAL-USB"], ["FILA-PLA", "FILA-ABS"]])}
STEMS = """Aarohan Abhyudaya Advaya Agnivesh Akshaya Amogha Anvaya Arkaya Ashlesha Atharva Bhaskara Bhumija Chaitanya Chakravyuh Charaka Dakshin Devarshi Dhanvi Dhruvaksh Drishti Ekagra Ganaka Garuda Girivana Harivansh Himadri
Indraja Ishanya Jaladhi Jyotirmay Kalpavriksh Kanishka Kartavya Kaustubh Kshitij Lohitya Madhuvan Mahendragiri Malhar Manthana Mayukha Meghdoot Mrigasira Nakshatra Navodaya Nilgiri Nirvaan Ojasvi Padmanabh Panchajanya Parikrama
Pinaka Prabhat Pragyan Pranava Prithvija Purvodaya Raghuvir Rashmika Rudraksh Sahasra Samanvay Samudra Sankalpa Saptarishi Satyaki Shatadru Shivalik Siddhant Somnath Sudarshan Suryodaya Swarnim Tamraparni Tejaswi Triveni Udaygiri
Ujjwal Upanishad Vaidehi Vajrayudh Vallabh Varenya Vasundhara Vedavathi Vetravati Vidyut Vikramaditya Vindhya Vishwakarma Yashoda Yugantar Zenithra Aravalli Bodhivriksh Chandrakala Deepstambh Falguni Gomukh Hemavati Kaverika Lakshyaveda""".split()
PEOPLE = ["Ananya Iyer", "Rohan Kulkarni", "Priya Nair", "Karthik Reddy", "Sneha Patil", "Arjun Menon", "Meera Joshi", "Vikram Shetty", "Divya Rao", "Siddharth Gupta", "Kavya Hegde", "Aditya Verma", "Nandini Pillai", "Rahul Deshpande", "Ishita Bhat",
          "Pranav Naidu", "Lakshmi Krishnan", "Harsh Agarwal", "Pooja Sharma", "Suresh Chatterjee"]
JOBS = ["Purchase Manager", "CTO", "Head of Engineering", "Lab In-charge", "Founder", "Robotics Lead", "Stores Manager"]
ISSUES = [("Critical", "Unit stopped working on the production line"), ("High", "Received the wrong item in the shipment"), ("High", "Device not detected after firmware update"), ("Medium", "Needs help with driver installation"),
          ("Medium", "Missing cable in the box"), ("Low", "Asked for a copy of the invoice"), ("Low", "Warranty registration question")]
NEWS = [("Funding", "{n} raises Rs {c} crore to expand {f}", "The company said it will grow its engineering team and buy new hardware for {w}."), ("Expansion", "{n} opens a new facility in {p}", "The new site will work on {w} and needs equipment over the next two quarters."),
        ("Tender", "{n} invites bids for {i}", "Bids are invited for supply of {i} with one year of support."), ("Hiring", "{n} is hiring robotics engineers in {p}", "Open positions mention {w} and {i}."), ("Grant", "{n} receives a grant for a robotics lab", "The grant covers {i} and training.")]
SHORT = {"Institute": "Inst.", "Technology": "Tech", "Automation": "Automn", "Robotics": "Robotix", "Engineering": "Engg", "International": "Intl", "Systems": "Sys", "Precision": "Precison", "Mechatronics": "Mechatronix", "Healthcare": "Health Care", "Prototyping": "Protyping"}


def slip(rng: random.Random, name: str) -> str:
    """One typing mistake, a shortened word, or a dropped legal ending, as people make them."""
    how = rng.random()
    words = name.split()
    if how < 0.25:
        words = [SHORT.get(w, w) for w in words]
    elif how < 0.8:
        i = max(range(len(words)), key=lambda k: len(words[k]) if words[k] not in ("Private", "Limited") else 0)
        w = words[i]
        k = rng.randrange(1, max(2, len(w) - 1))
        words[i] = rng.choice([w[:k] + w[k + 1:], w[:k] + w[k] * 2 + w[k + 1:], w[:k - 1] + w[k] + w[k - 1] + w[k + 1:] if k > 1 else w[:k] + w[k + 1:]])
    return " ".join(words)


def generate(seed: int = 11, companies: int = 130, leads: int = 26) -> tuple[dict[str, list[list]], dict[str, list[str]]]:
    """(sheets with their headings, the true company of every row in the same order)."""
    rng = random.Random(seed)
    stems = STEMS[:]
    rng.shuffle(stems)
    weights = [p[4] for p in PLACES]
    used: set[str] = set()

    def phone() -> str:
        while True:
            p = rng.choice("6789") + "".join(rng.choice("0123456789") for _ in range(9))
            if p not in used:
                used.add(p)
                return p

    def company(n: int, field: str) -> dict:
        tails, bundles = FIELDS[field]
        stem, tail = stems[n % len(stems)], rng.choice(tails)
        if n >= len(stems):  # a second, different company with the same first word: they must not be merged
            tail = rng.choice([t for t in tails if t not in made.get(stem, ())] or [tail + " South"])
        made.setdefault(stem, set()).add(tail)
        school = field == "Education"
        city, code, state, pins, _ = rng.choices(PLACES, weights)[0]
        pan = make_pan(rng, "T" if school else "C", stem[0])
        brand = f"{stem} {tail}"
        dom = re.sub(r"[^a-z]", "", brand.lower())[:20] + rng.choice([".in", ".com", ".co.in"])
        people = rng.sample(PEOPLE, 2)
        return {"key": f"C{n:03d}", "brand": brand, "legal": brand if school else brand + " Private Limited", "field": field, "city": city, "code": code, "state": state, "pin": rng.choice(pins), "gstin": make_gstin(code, pan), "pan": pan,
                "domain": dom, "phone": phone(), "people": people, "mail": f"{people[0].split()[0].lower()}@{dom}", "bundles": bundles}
    made: dict[str, set[str]] = {}
    names = list(FIELDS)
    cos = [company(n, rng.choices(names, [4, 3, 4, 5, 2, 3])[0]) for n in range(companies)]
    newcomers = [company(companies + n, rng.choices(names, [4, 4, 4, 2, 2, 1])[0]) for n in range(leads)]
    stamp = lambda d: d.strftime(rng.choice(["%d-%m-%Y", "%d/%m/%Y", "%d-%b-%Y"]))  # noqa: E731
    day = lambda: FIRST + timedelta(days=rng.randrange(30))  # noqa: E731

    def city(c: dict) -> str:
        return rng.choice(CITY_SLIPS.get(c["city"], [c["city"]]))

    def dial(p: str) -> str:
        return rng.choice([p, f"+91 {p[:5]} {p[5:]}", f"0{p}", f"{p[:5]}-{p[5:]}"])
    sheets: dict[str, list[list]] = {}
    truth: dict[str, list[str]] = {}

    def sheet(title: str, head: list[str]):
        sheets[title], truth[title] = [head], []

        def add(c: dict, *row) -> None:
            sheets[title].append(list(row)); truth[title].append(c["key"])
        return add

    add = sheet("Customer Master", ["Customer ID", "Company Name", "GST No.", "Contact Person", "Designation", "E-mail ID", "Mobile", "City", "State", "Pin Code", "Industry", "Customer Since"])
    no = 1000
    for c in cos:
        if rng.random() < 0.1:
            continue  # bought without ever being entered in the customer list
        for again in range(2 if rng.random() < 0.16 else 1):  # the same company entered twice
            no += 1
            who = c["people"][again]
            gst = c["gstin"] if rng.random() < (0.72 if not again else 0.15) else ""
            if gst and rng.random() < 0.05:
                gst = corrupt_gstin(gst, "checksum")
            add(c, f"CU-{no}", slip(rng, c["brand"]) if again else rng.choice([c["legal"], c["brand"]]), gst, who, rng.choice(JOBS), c["mail"] if not again else f"{who.split()[0].lower()}@{c['domain']}", dial(c["phone"]) if not again or rng.random() < 0.5 else "",
                city(c), c["state"], c["pin"] if rng.random() < 0.92 else "", c["field"] if rng.random() < 0.95 else "", stamp(FIRST - timedelta(days=rng.randrange(30, 900))))
    add = sheet("Sales Register", ["Invoice No", "Invoice Date", "Party Name", "GSTIN/UIN", "Place", "Pincode", "Item Code", "Item Description", "Qty", "Rate", "Amount", "Payment Status"])
    inv = 4100
    bill: list[tuple[date, dict, list[str]]] = []
    for c in cos:
        visits = rng.choices([0, 1, 2, 3, 4], [6, 34, 32, 18, 10])[0]
        days = sorted(rng.sample(range(30), visits))
        steady = visits >= 3 and rng.random() < 0.6  # buys the same consumable at a regular interval
        gap = rng.choice([7, 8, 9, 10])
        for k in range(visits):
            d = FIRST + timedelta(days=(days[0] % 4 + k * gap) if steady else days[k])
            goods = list(c["bundles"][0] if steady else rng.choices(c["bundles"], [5, 4, 3, 2, 2][:len(c["bundles"])])[0])
            goods = [g for g in goods if rng.random() < 0.85] or goods[:1]
            if rng.random() < 0.08:
                goods.append(rng.choice(list(CATALOG)))
            bill.append((min(d, LAST), c, list(dict.fromkeys(goods))))
    for d, c, goods in sorted(bill, key=lambda b: (b[0], b[1]["key"])):
        inv += 1
        name = rng.choice([c["legal"].upper(), c["legal"].replace("Private Limited", "Pvt Ltd"), c["brand"], slip(rng, c["brand"])])
        gst = c["gstin"] if rng.random() < 0.78 else ""
        paid = rng.choices(["Paid", "Due", "Overdue"], [70, 22, 8])[0]
        for g in goods:
            title, _, price = CATALOG[g]
            qty = rng.randint(1, 2) if price > 60000 else rng.randint(1, 6) if price > 9000 else rng.randint(2, 40)
            add(c, f"INV/26-27/{inv}", stamp(d), name, gst, city(c), c["pin"] if rng.random() < 0.8 else "", g if rng.random() < 0.9 else "", title if rng.random() < 0.9 else slip(rng, title), qty, price, qty * price, paid)
    add = sheet("Support Tickets", ["Ticket No", "Raised On", "Customer", "Phone", "E-mail", "Priority", "Status", "Issue"])
    for n in range(46):
        c = rng.choice(cos)
        sev, text = rng.choices(ISSUES, [1, 2, 2, 5, 4, 3, 3])[0]
        by_phone = rng.random() < 0.6
        add(c, f"TKT-{700 + n}", stamp(day()), rng.choice([c["brand"], slip(rng, c["brand"]), c["brand"].upper()]), dial(c["phone"]) if by_phone else "", "" if by_phone and rng.random() < 0.6 else f"{rng.choice(c['people']).split()[0].lower()}@{c['domain']}", sev, rng.choice(["Open", "Closed", "Closed", "In Progress"]), text)
    add = sheet("Website Enquiries", ["Enquiry No", "Enquiry Date", "Company", "Contact Name", "Email", "Phone", "City", "Product Required", "Quantity", "Approx Value"])
    for n in range(58):
        c = rng.choice(newcomers[:18]) if n % 3 == 0 else rng.choice(cos)
        g = rng.choice(rng.choice(c["bundles"]))
        qty = rng.randint(1, 10)
        free = rng.random() < 0.3
        who = rng.choice(c["people"])
        mail = f"{re.sub('[^a-z]', '', c['brand'].lower())[:16]}@gmail.com" if free else f"{who.split()[0].lower()}@{c['domain']}"
        add(c, f"ENQ-{300 + n}", stamp(day()), rng.choice([c["brand"], slip(rng, c["brand"]), c["brand"].lower()]), who, mail, dial(c["phone"]) if rng.random() < 0.7 else "", city(c), CATALOG[g][0] if rng.random() < 0.85 else slip(rng, CATALOG[g][0]), qty, qty * CATALOG[g][2])
    add = sheet("Public Information", ["Company", "City", "Industry", "Type", "Headline", "Summary", "Link", "Date"])
    for n, c in enumerate(newcomers + rng.sample(cos, 14)):
        kind, head, more = rng.choice([x for x in NEWS if x[0] not in (("Funding",) if c["field"] == "Education" else ("Grant", "Tender"))])
        item = CATALOG[rng.choice(rng.choice(c["bundles"]))][0]
        words = {"n": c["brand"], "c": rng.choice([4, 8, 12, 25, 40]), "f": c["field"].lower(), "p": c["city"], "w": c["field"].lower(), "i": item}
        add(c, c["brand"], c["city"], c["field"], kind, head.format(**words), more.format(**words), f"https://example.com/news/{2600 + n}", stamp(day()))
    sheets["Price List"] = [["Item Code", "Item Name", "Category", "Unit Price", "HSN"]] + [[k, n, cat, p, ""] for k, (n, cat, p) in CATALOG.items()]
    truth["Price List"] = []
    return sheets, truth


# The machine each kind of customer builds in the 12-month file, and how often each part is ordered with it.
BUILDS = {
    "amr": ("Warehouse Robotics", ["JET-NX16", "LIDAR-S2", "CAM-D435", "MOTOR-HUB", "AGV-WHEEL", "LIPO-5200"], ["IMU-BNO"]),
    "drone": ("Drones and UAV", ["FRAME-F450", "FC-PIX", "MOTOR-BLDC", "ESC-30A", "PROP-10", "LIPO-5200"], ["CAM-HQ"]),
    "arm": ("Factory Automation", ["ARM-6DOF", "GRIP-2F", "CAM-D435", "JET-NX16"], ["PCB-ASM"]),
    "motion": ("Medical Devices", ["STEP-N17", "DRV-TMC", "ESP32-S3"], ["PCB-ASM"]),
    "learn": ("Education", ["ARD-UNO-R4", "SENSOR-37", "SERVO-MG996"], ["SOLD-938", "RPI5-8GB"]),
    None: ("Product Design", ["PRINT-FDM", "FILA-PLA", "FILA-ABS"], ["PCB-ASM"]),  # builds no robot: the right answer is "not sure"
}
PER = {"MOTOR-HUB": 2, "STEP-N17": 3, "DRV-TMC": 3, "SERVO-MG996": 2}


def year(seed: int = 26, companies: int = 96) -> tuple[dict[str, list[list]], dict[str, dict]]:
    """Twelve months for the leaving alert and the robot view, and the truth about every company:
    what it builds, which parts it buys elsewhere, and whether it stopped buying."""
    rng = random.Random(seed)
    first, last = date(2025, 12, 1), date(2026, 11, 30)
    stems = STEMS[:]
    rng.shuffle(stems)
    stamp = lambda d: d.strftime("%d-%m-%Y")  # noqa: E731
    cust, sales, tickets, asks, truth = [], [], [], [], {}
    phones = iter(rng.sample(range(10 ** 9), companies))
    inv = 1200
    bill: list[tuple] = []
    for n in range(companies):
        kind = rng.choices(list(BUILDS), [5, 5, 4, 3, 5, 2])[0]
        field, parts, more = BUILDS[kind]
        brand = f"{stems[n]} {rng.choice(FIELDS[field][0])}"
        city, code, state, pins, _ = rng.choices(PLACES, [p[4] for p in PLACES])[0]
        gst, pin = make_gstin(code, make_pan(rng, "T" if field == "Education" else "C", brand[0])), rng.choice(pins)
        dom, who = re.sub(r"[^a-z]", "", brand.lower())[:20] + ".in", rng.choice(PEOPLE)
        mail, dial = f"{who.split()[0].lower()}@{dom}", f"9{next(phones):09d}"
        elsewhere = rng.sample(parts, rng.choice([0, 1, 1, 2]) if len(parts) >= 6 else rng.choice([0, 1]) if len(parts) >= 4 else 0)
        ours = [p for p in parts if p not in elsewhere]
        rhythm = rng.choice([14, 18, 21, 25, 30, 30, 35, 45])
        left = rng.random() < 0.2
        stop = last - timedelta(days=int(rhythm * rng.uniform(2.4, 4))) if left else last
        stop = max(stop, first + timedelta(days=rhythm * 5))
        truth[brand] = {"kind": kind, "elsewhere": elsewhere, "left": left, "rhythm": rhythm}
        cust.append([f"CU-{2000 + n}", brand if field == "Education" else brand + " Private Limited", gst, who, rng.choice(JOBS), mail, dial, city, state, pin, field if rng.random() < 0.8 else "", stamp(first - timedelta(days=rng.randrange(30, 900)))])
        d, k, size = first + timedelta(days=rng.randrange(rhythm)), 0, rng.choice([1, 1, 2, 3])
        while d <= stop:
            goods = ours if k == 0 else [p for p in ours if rng.random() < 0.55] or ours[:1]
            goods = goods + [m for m in more if rng.random() < 0.15]
            bill.append((d, n, brand, gst, city, pin, [(g, max(1, round(size * PER.get(g, 1) * (1 + k / 8)))) for g in goods]))
            d, k = d + timedelta(days=max(3, round(rng.gauss(rhythm, rhythm * 0.16)))), k + 1
        gone = bill[-1][0]
        if left and rng.random() < 0.7:
            sev, text = rng.choice(ISSUES[:3])
            tickets.append((min(last, gone + timedelta(days=rng.randrange(2, 9))), brand, dial, mail, sev, "Open", text))
        elif rng.random() < 0.35:
            sev, text = rng.choice(ISSUES[3:])
            tickets.append((first + timedelta(days=rng.randrange(360)), brand, dial, mail, sev, "Resolved", text))
        if rng.random() < 0.3:
            g = rng.choice(elsewhere or ours)
            asks.append((min(last, gone + timedelta(days=rng.randrange(4, 12))) if left else last - timedelta(days=rng.randrange(20)), brand, who, mail, dial, city, CATALOG[g][0], rng.randint(1, 6), g))
    for d, _, brand, gst, city, pin, goods in sorted(bill, key=lambda b: (b[0], b[1])):
        inv += 1
        name, paid = rng.choice([brand, brand.upper(), slip(rng, brand)]), rng.choices(["Paid", "Due", "Overdue"], [88, 8, 4])[0]
        for g, q in goods:
            sales.append([f"INV/{inv}", stamp(d), name, gst if rng.random() < 0.85 else "", city, pin, g, CATALOG[g][0], q, CATALOG[g][2], q * CATALOG[g][2], paid])
    return {
        "Customer Master": [["Customer ID", "Company Name", "GST No.", "Contact Person", "Designation", "E-mail ID", "Mobile", "City", "State", "Pin Code", "Industry", "Customer Since"]] + cust,
        "Sales Register": [["Invoice No", "Invoice Date", "Party Name", "GSTIN/UIN", "Place", "Pincode", "Item Code", "Item Description", "Qty", "Rate", "Amount", "Payment Status"]] + sales,
        "Support Tickets": [["Ticket No", "Raised On", "Customer", "Phone", "E-mail", "Priority", "Status", "Issue"]] + [[f"TKT-{900 + n}", stamp(t[0]), t[1], t[2], t[3], t[4], t[5], t[6]] for n, t in enumerate(sorted(tickets))],
        "Website Enquiries": [["Enquiry No", "Enquiry Date", "Company", "Contact Name", "Email", "Phone", "City", "Product Required", "Quantity", "Approx Value"]] + [[f"ENQ-{500 + n}", stamp(a[0]), *a[1:8], a[7] * CATALOG[a[8]][2]] for n, a in enumerate(sorted(asks))],
        "Price List": [["Item Code", "Item Name", "Category", "Unit Price", "HSN"]] + [[k, n, cat, p, ""] for k, (n, cat, p) in CATALOG.items()],
    }, truth


def workbook(sheets: dict[str, list[list]], path: Path, titled: str | None = None, period: str = "1 November 2026 to 30 November 2026") -> None:
    from openpyxl import Workbook
    from openpyxl.styles import Font, PatternFill
    wb = Workbook()
    wb.remove(wb.active)
    for title, rows in sheets.items():
        ws = wb.create_sheet(title)
        if titled == title:  # as accounting programs export it: a title and an empty line first
            ws.append([f"Sales Register, {period}"]); ws.append([])
        for r in rows:
            ws.append(r)
        head = 3 if titled == title else 1
        for cell in ws[head]:
            cell.font = Font(bold=True, color="FFFFFF"); cell.fill = PatternFill("solid", fgColor="1F3A5F")
        ws.freeze_panes = f"A{head + 1}"
        for col in ws.columns:
            ws.column_dimensions[col[head - 1].column_letter].width = min(44, max(11, max(len(str(c.value or "")) for c in col[head - 1:60]) + 2))
    wb.save(path)


TEMPLATE = {
    "Customers": [["Customer ID", "Company Name", "GSTIN", "Contact Person", "Designation", "Email", "Phone", "City", "State", "PIN Code", "Industry"], ["CU-1", "Example Robotics Pvt Ltd", "", "Name Surname", "Purchase Manager", "name@example.com", "", "Bengaluru", "Karnataka", "560058", "Factory Automation"]],
    "Orders": [["Invoice No", "Invoice Date", "Company Name", "GSTIN", "City", "PIN Code", "Item Code", "Item Name", "Qty", "Rate", "Amount", "Payment Status"], ["INV-1", "15-11-2026", "Example Robotics Pvt Ltd", "", "Bengaluru", "560058", "RPI5-8GB", "Raspberry Pi 5 8GB", 5, 9200, 46000, "Paid"]],
    "Support": [["Ticket No", "Date", "Company Name", "Phone", "Email", "Priority", "Status", "Issue"], ["TKT-1", "18-11-2026", "Example Robotics", "", "name@example.com", "High", "Open", "Device not detected"]],
    "Enquiries": [["Enquiry No", "Date", "Company Name", "Contact Name", "Email", "Phone", "City", "Product Name", "Quantity", "Estimated Value"], ["ENQ-1", "20-11-2026", "Example Robotics", "Name Surname", "name@example.com", "", "Bengaluru", "Raspberry Pi 5 8GB", 2, 18400]],
    "Public Information": [["Company", "City", "Industry", "Type", "Headline", "Summary", "Link", "Date"], ["Another Company Pvt Ltd", "Pune", "Factory Automation", "Expansion", "Another Company opens a new facility", "", "https://example.com/news/1", "21-11-2026"]],
    "Products": [["Item Code", "Item Name", "Category", "Unit Price"], ["RPI5-8GB", "Raspberry Pi 5 8GB", "Development Boards", 9200]],
}

if __name__ == "__main__":
    out = ROOT / "samples"
    out.mkdir(exist_ok=True)
    s, _ = generate()
    workbook(s, out / "SUTRA_sample_month.xlsx", "Sales Register")
    y, _ = year()
    workbook(y, out / "SUTRA_sample_year.xlsx", "Sales Register", "1 December 2025 to 30 November 2026")
    workbook(TEMPLATE, out / "SUTRA_template.xlsx")
    print({k: len(v) - 1 for k, v in s.items()})
