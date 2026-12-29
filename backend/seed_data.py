"""Deterministic synthetic Indian B2B dataset for Think Robotics (Atlantis Robotics Pvt. Ltd.).

All customers, contacts, invoices, tickets and public signals are SYNTHETIC demo data.
Every valid GSTIN is produced programmatically through ``gstin_check_digit``.
"""
from __future__ import annotations

import json
import random
import os
from datetime import date, timedelta
from itertools import combinations
from typing import Any

from .gstin_utils import corrupt_gstin, is_valid_gstin, make_gstin, make_pan

SEED = 2026
SYNTHETIC_REFERENCE_DATE = date(2026, 12, 6)


def _reference_date() -> date:
    """"As-of" date for recency maths. The synthetic dataset is pinned to 2026-12-06 so the demo is
    deterministic; with real data (SUTRA_DEMO_MODE=false) it is today unless SUTRA_AS_OF_DATE is set."""
    override = os.environ.get("SUTRA_AS_OF_DATE")
    if override:
        return date.fromisoformat(override)
    if os.environ.get("SUTRA_DEMO_MODE", "true").strip().lower() in ("0", "false", "no", "off"):
        return date.today()
    return SYNTHETIC_REFERENCE_DATE


REFERENCE_DATE = _reference_date()

# ----------------------------------------------------------------------------- catalog
# "hsn": the 4-digit HSN heading (SAC for services) that looks closest. Demo values: an accountant has to confirm them.
CATALOG: dict[str, dict[str, Any]] = {
    "JETSON-ORIN-NANO-SUPER": {"name": "NVIDIA Jetson Orin Nano Super Developer Kit", "price": 24999.0, "category": "Edge AI Compute", "hsn": "8471"},
    "JETSON-ORIN-NX-16": {"name": "NVIDIA Jetson Orin NX 16GB Production Module", "price": 68500.0, "category": "Edge AI Compute", "hsn": "8471"},
    "JETSON-AGX-ORIN-64": {"name": "NVIDIA Jetson AGX Orin 64GB Developer Kit", "price": 198000.0, "category": "Edge AI Compute", "hsn": "8471"},
    "SIMA-DEVKIT-3": {"name": "SiMa DevKit 3.0 Edge AI Kit", "price": 89000.0, "category": "Edge AI Compute", "hsn": "8471"},
    "RPI5-8G-IND": {"name": "Raspberry Pi 5 8GB Industrial Kit", "price": 9200.0, "category": "Dev Boards & Displays", "hsn": "8471"},
    "ESP32-S3-AI-MIC": {"name": "ESP32-S3 AI Dual-Mic Development Board", "price": 2450.0, "category": "Dev Boards & Displays", "hsn": "8543"},
    "WS-071-DUAL-EYE-LCD": {"name": "Waveshare 0.71inch Double Eye Round LCD Display Module", "price": 1849.99, "category": "Dev Boards & Displays", "hsn": "8524"},
    "COBOT-6DOF-KIT": {"name": "6-DOF Collaborative Robotic Arm (Cobot) Kit", "price": 345000.0, "category": "Robotic Arms", "hsn": "8428"},
    "LIDAR-SS-2D3D": {"name": "2D/3D Industrial Solid-State LiDAR Sensor", "price": 42500.0, "category": "Vision & LiDAR", "hsn": "9015"},
    "ARDUCAM-STEREO-IND": {"name": "Arducam Industrial Stereo Camera Kit", "price": 18900.0, "category": "Vision & LiDAR", "hsn": "8525"},
    "TR-0615-BLDC-4PK": {"name": "ThinkRobotics 0615 Brushless Motor Pack of 4", "price": 689.99, "category": "Drones & Motors", "hsn": "8501"},
    "DRONE-SURVEY-KIT": {"name": "Autonomous Survey Drone Frame & Avionics Kit", "price": 78000.0, "category": "Drones & Motors", "hsn": "8806"},
    "YIHUA-938D": {"name": "YIHUA 938D Portable Tweezers Soldering Station", "price": 11500.0, "category": "Tools & Soldering", "hsn": "8515"},
    "SVC-3DP-BATCH": {"name": "3D Printing Service — Industrial Batch", "price": 35000.0, "category": "Fabrication Services", "hsn": "9988"},
    "SVC-PCB-STACK": {"name": "PCB Stack Fabrication & Assembly Service", "price": 52000.0, "category": "Fabrication Services", "hsn": "9988"},
    "SVC-BUILDBOX": {"name": "Build Box Custom Turnkey Kit Service", "price": 95000.0, "category": "Sourcing & Turnkey", "hsn": "9988"},
    "SVC-BULK-SOURCING": {"name": "Component & Machinery Bulk Sourcing Contract", "price": 180000.0, "category": "Sourcing & Turnkey", "hsn": "9985"},
}

# Current list prices where they differ from the price on past invoices. Read from public product pages
# on thinkrobotics.com, 24 Dec 2026. Past invoices keep the price that was charged. Everything else in
# the catalogue is a demo price: replace it with the real price list before quoting a customer.
LIST_PRICES = {"JETSON-ORIN-NANO-SUPER": 49999.99, "JETSON-ORIN-NX-16": 82529.99, "JETSON-AGX-ORIN-64": 396299.99}


def list_price(sku: str) -> float:
    return LIST_PRICES.get(sku, CATALOG[sku]["price"])


QTY_RANGE = {
    "JETSON-ORIN-NANO-SUPER": (2, 14), "JETSON-ORIN-NX-16": (2, 10), "JETSON-AGX-ORIN-64": (1, 4),
    "SIMA-DEVKIT-3": (1, 4), "RPI5-8G-IND": (5, 40), "ESP32-S3-AI-MIC": (10, 80),
    "WS-071-DUAL-EYE-LCD": (5, 30), "COBOT-6DOF-KIT": (1, 2), "LIDAR-SS-2D3D": (1, 6),
    "ARDUCAM-STEREO-IND": (2, 10), "TR-0615-BLDC-4PK": (10, 60), "DRONE-SURVEY-KIT": (1, 5),
    "YIHUA-938D": (2, 10), "SVC-3DP-BATCH": (1, 2), "SVC-PCB-STACK": (1, 2),
    "SVC-BUILDBOX": (1, 2), "SVC-BULK-SOURCING": (1, 1),
}

VERTICAL_POOL = {
    "Warehouse AMR": ["JETSON-ORIN-NANO-SUPER", "JETSON-ORIN-NX-16", "LIDAR-SS-2D3D", "RPI5-8G-IND", "ARDUCAM-STEREO-IND", "SVC-PCB-STACK"],
    "Agri-Drones": ["DRONE-SURVEY-KIT", "TR-0615-BLDC-4PK", "ESP32-S3-AI-MIC", "JETSON-ORIN-NANO-SUPER", "SVC-3DP-BATCH"],
    "Factory Automation": ["COBOT-6DOF-KIT", "ARDUCAM-STEREO-IND", "LIDAR-SS-2D3D", "JETSON-ORIN-NX-16", "SVC-PCB-STACK", "SVC-BULK-SOURCING"],
    "Defense/Aerospace R&D": ["JETSON-AGX-ORIN-64", "SIMA-DEVKIT-3", "LIDAR-SS-2D3D", "SVC-PCB-STACK", "DRONE-SURVEY-KIT"],
    "STEAM/University Robotics Labs": ["RPI5-8G-IND", "ESP32-S3-AI-MIC", "WS-071-DUAL-EYE-LCD", "YIHUA-938D", "TR-0615-BLDC-4PK", "JETSON-ORIN-NANO-SUPER"],
    "Medical Robotics": ["JETSON-ORIN-NX-16", "ARDUCAM-STEREO-IND", "COBOT-6DOF-KIT", "SVC-PCB-STACK", "SVC-3DP-BATCH"],
}

# ----------------------------------------------------------------------------- geography
HUBS: dict[str, dict[str, str]] = {
    "BLR-EC": {"city": "Bengaluru", "area": "Electronics City", "state": "29", "pin": "560100", "region": "Bengaluru"},
    "BLR-YEL": {"city": "Bengaluru", "area": "Yelahanka Satellite Town", "state": "29", "pin": "560106", "region": "Bengaluru"},
    "BLR-BEL": {"city": "Bengaluru", "area": "Bellandur", "state": "29", "pin": "560103", "region": "Bengaluru"},
    "BLR-BOM": {"city": "Bengaluru", "area": "Muthanallur/Bommasandra", "state": "29", "pin": "560099", "region": "Bengaluru"},
    "BLR-PEE": {"city": "Bengaluru", "area": "Peenya Industrial Area", "state": "29", "pin": "560058", "region": "Bengaluru"},
    "BLR-WF": {"city": "Bengaluru", "area": "Whitefield", "state": "29", "pin": "560066", "region": "Bengaluru"},
    "PUN-BHO": {"city": "Pune", "area": "Bhosari MIDC", "state": "27", "pin": "411026", "region": "Pune"},
    "PUN-PIM": {"city": "Pune", "area": "Pimpri", "state": "27", "pin": "411018", "region": "Pune"},
    "PUN-CHI": {"city": "Pune", "area": "Chinchwad East", "state": "27", "pin": "411019", "region": "Pune"},
    "PUN-HIN": {"city": "Pune", "area": "Hinjewadi IT Park", "state": "27", "pin": "411057", "region": "Pune"},
    "PUN-HAD": {"city": "Pune", "area": "Hadapsar I.E.", "state": "27", "pin": "411013", "region": "Pune"},
    "HYD-HIT": {"city": "Hyderabad", "area": "HITEC City", "state": "36", "pin": "500081", "region": "Hyderabad"},
    "HYD-BAL": {"city": "Hyderabad", "area": "Balanagar IDA", "state": "36", "pin": "500037", "region": "Hyderabad"},
    "CHE-GUI": {"city": "Chennai", "area": "Guindy", "state": "33", "pin": "600032", "region": "Chennai"},
    "GGN-UV": {"city": "Gurugram", "area": "Udyog Vihar", "state": "06", "pin": "122016", "region": "NCR"},
    "NOI-59": {"city": "Noida", "area": "Sector 59 / 127", "state": "09", "pin": "201301", "region": "NCR"},
    "NOI-57": {"city": "Noida", "area": "Sector 57", "state": "09", "pin": "201309", "region": "NCR"},
    "DEL-OKH": {"city": "New Delhi", "area": "Okhla Industrial Estate", "state": "07", "pin": "110020", "region": "NCR"},
}

FREEMAIL = {"gmail.com", "yahoo.com", "outlook.com", "hotmail.com", "rediffmail.com"}
RESELLER_DOMAINS = {"robokart-distribution.in", "swiftship3pl.in"}

FIRST = ["Ananya", "Rohan", "Priya", "Karthik", "Sneha", "Arjun", "Meera", "Vikram", "Divya", "Siddharth",
         "Kavya", "Aditya", "Nandini", "Rahul", "Ishita", "Pranav", "Lakshmi", "Harsh", "Pooja", "Suresh",
         "Deepa", "Manoj", "Shreya", "Ajay", "Revathi", "Nikhil", "Anjali", "Gautam", "Swati", "Varun"]
LAST = ["Iyer", "Kulkarni", "Reddy", "Sharma", "Nair", "Deshpande", "Rao", "Menon", "Patil", "Gupta",
        "Krishnan", "Joshi", "Hegde", "Verma", "Pillai", "Bhat", "Chatterjee", "Shetty", "Agarwal", "Naidu"]
TITLES = ["Head of Procurement", "CTO", "Robotics Lead", "Purchase Manager", "VP Engineering",
          "Lab Director", "Hardware Lead", "Supply Chain Manager", "Founder & CEO", "Perception Engineer"]

# key, legal name, brand, vertical, hub, extra-branch hubs, PAN status, flags
ACCOUNTS: list[tuple[str, str, str, str, str, list[str], str, set[str]]] = [
    ("A01", "Vayu Autonomous Systems Pvt. Ltd.", "Vayu Autonomous Systems", "Agri-Drones", "BLR-YEL", ["PUN-HIN", "HYD-HIT"], "C", {"drift", "nano_only", "funding", "hiring", "drone_repeat", "high_ticket", "big"}),
    ("A02", "Kinetix Warehouse Robotics Pvt. Ltd.", "Kinetix Warehouse Robotics", "Warehouse AMR", "BLR-BOM", ["PUN-CHI"], "C", {"drift", "critical_ticket", "big", "typo_crm"}),
    ("A03", "Ashwa Defence Dynamics Pvt. Ltd.", "Ashwa Defence Dynamics", "Defense/Aerospace R&D", "HYD-BAL", ["BLR-PEE"], "C", {"tender", "big"}),
    ("A04", "Sanjeevani Surgical Robotics Pvt. Ltd.", "Sanjeevani Surgical Robotics", "Medical Robotics", "CHE-GUI", ["BLR-WF"], "C", {"perception_gap", "funding"}),
    ("A05", "Prakriti AgriTech Drones Pvt. Ltd.", "Prakriti AgriTech Drones", "Agri-Drones", "PUN-HAD", ["HYD-BAL"], "C", {"drone_repeat", "drift"}),
    ("A06", "Trinetra Vision Systems Pvt. Ltd.", "Trinetra Vision Systems", "Factory Automation", "PUN-BHO", ["BLR-EC", "CHE-GUI"], "C", {"drift", "big", "typo_rfq"}),
    ("A07", "Nimbus AMR Labs Pvt. Ltd.", "Nimbus AMR Labs", "Warehouse AMR", "GGN-UV", ["NOI-59"], "C", {"nano_only", "hiring", "perception_gap"}),
    ("A08", "Bhosari Precision Automation Pvt. Ltd.", "Bhosari Precision Automation", "Factory Automation", "PUN-BHO", [], "C", {"estate_trap"}),
    ("A09", "Bhosari Precision Drives Pvt. Ltd.", "Bhosari Precision Drives", "Factory Automation", "PUN-BHO", [], "C", {"estate_trap", "perception_gap"}),
    ("A10", "Electrocity Mechatronics Pvt. Ltd.", "Electrocity Mechatronics", "Factory Automation", "BLR-EC", [], "C", {"estate_trap"}),
    ("A11", "Electrocity Motion Controls Pvt. Ltd.", "Electrocity Motion Controls", "Factory Automation", "BLR-EC", [], "C", {"estate_trap", "critical_ticket"}),
    ("A12", "Kaveri Institute of Technology - Centre for Robotics", "Kaveri Institute of Technology", "STEAM/University Robotics Labs", "BLR-BEL", [], "T", {"grant"}),
    ("A13", "Deccan Engineering College ROS Lab", "Deccan Engineering College", "STEAM/University Robotics Labs", "HYD-HIT", [], "T", {"grant", "typo_crm"}),
    ("A14", "Sahyadri STEAM Academy Trust", "Sahyadri STEAM Academy", "STEAM/University Robotics Labs", "PUN-PIM", [], "T", {"grant"}),
    ("A15", "Coromandel Institute of Science Robotics Centre", "Coromandel Institute of Science", "STEAM/University Robotics Labs", "CHE-GUI", [], "T", set()),
    ("A16", "Yamuna Technical University Drone Lab", "Yamuna Technical University", "STEAM/University Robotics Labs", "DEL-OKH", [], "G", {"grant", "drone_repeat"}),
    ("A17", "Orbitron Space Robotics Pvt. Ltd.", "Orbitron Space Robotics", "Defense/Aerospace R&D", "BLR-WF", [], "C", {"funding", "big"}),
    ("A18", "Krishi Drone Works LLP", "Krishi Drone Works", "Agri-Drones", "HYD-HIT", [], "F", {"drone_repeat", "review"}),
    ("A19", "Matsya Underwater Robotics Pvt. Ltd.", "Matsya Underwater Robotics", "Defense/Aerospace R&D", "CHE-GUI", [], "C", {"perception_gap"}),
    ("A20", "Pragati Factory Automation Pvt. Ltd.", "Pragati Factory Automation", "Factory Automation", "PUN-CHI", [], "C", {"freemail_trap"}),
    ("A21", "Lakshya Motion Robotics Pvt. Ltd.", "Lakshya Motion Robotics", "Warehouse AMR", "NOI-59", [], "C", {"nano_only", "funding"}),
    ("A22", "Swayam Mobility AI Pvt. Ltd.", "Swayam Mobility AI", "Warehouse AMR", "BLR-BEL", [], "C", {"reseller_trap", "review"}),
    ("A23", "Dhanvantari MedTech Robotics Pvt. Ltd.", "Dhanvantari MedTech Robotics", "Medical Robotics", "HYD-HIT", [], "C", {"high_ticket"}),
    ("A24", "Arka Embedded Vision Pvt. Ltd.", "Arka Embedded Vision", "Factory Automation", "BLR-EC", [], "C", set()),
    ("A25", "Vega Rover Labs Pvt. Ltd.", "Vega Rover Labs", "Defense/Aerospace R&D", "PUN-HIN", [], "C", {"hiring", "typo_rfq"}),
    ("A26", "Tarang Logistics Automation Pvt. Ltd.", "Tarang Logistics Automation", "Warehouse AMR", "GGN-UV", [], "C", {"perception_gap"}),
    ("A27", "Aranya Agri Robotics Pvt. Ltd.", "Aranya Agri Robotics", "Agri-Drones", "PUN-HAD", [], "C", {"drone_repeat"}),
    ("A28", "Neelgiri Instruments Pvt. Ltd.", "Neelgiri Instruments", "Factory Automation", "CHE-GUI", [], "C", set()),
    ("A29", "Sudarshan Defence Systems Pvt. Ltd.", "Sudarshan Defence Systems", "Defense/Aerospace R&D", "DEL-OKH", [], "C", {"tender", "big"}),
    ("A30", "Chakra Cobotics Pvt. Ltd.", "Chakra Cobotics", "Factory Automation", "PUN-PIM", [], "C", {"freemail_trap", "perception_gap"}),
    ("A31", "Bodhi STEM Labs Pvt. Ltd.", "Bodhi STEM Labs", "STEAM/University Robotics Labs", "NOI-57", [], "C", {"grant"}),
    ("A32", "Mitra Healthcare Robotics Pvt. Ltd.", "Mitra Healthcare Robotics", "Medical Robotics", "GGN-UV", [], "C", set()),
    ("A33", "Pavan Drone Systems Pvt. Ltd.", "Pavan Drone Systems", "Agri-Drones", "HYD-BAL", [], "C", {"drone_repeat", "critical_ticket"}),
    ("A34", "Ojas Robotics Pvt. Ltd.", "Ojas Robotics", "Warehouse AMR", "BLR-WF", [], "C", {"reseller_trap", "nano_only", "hiring"}),
    ("A35", "Indrayani Industrial Robotics Pvt. Ltd.", "Indrayani Industrial Robotics", "Factory Automation", "PUN-BHO", [], "C", {"estate_trap"}),
    ("A36", "Setu Autonomous Freight Pvt. Ltd.", "Setu Autonomous Freight", "Warehouse AMR", "HYD-HIT", [], "C", {"perception_gap"}),
    ("A37", "Kalpa Additive Manufacturing Pvt. Ltd.", "Kalpa Additive Manufacturing", "Factory Automation", "BLR-PEE", [], "C", set()),
    ("A38", "Agastya Aero Labs Pvt. Ltd.", "Agastya Aero Labs", "Defense/Aerospace R&D", "BLR-BOM", [], "C", {"typo_crm"}),
    ("A39", "Netra Surveillance Robotics Pvt. Ltd.", "Netra Surveillance Robotics", "Defense/Aerospace R&D", "NOI-59", [], "C", {"perception_gap"}),
    ("A40", "Vidyut EV Powertrain Pvt. Ltd.", "Vidyut EV Powertrain", "Factory Automation", "PUN-CHI", [], "C", {"freemail_trap"}),
    ("A41", "Shakti Humanoid Labs Pvt. Ltd.", "Shakti Humanoid Labs", "Defense/Aerospace R&D", "BLR-BEL", [], "C", {"reseller_trap", "funding"}),
    ("A42", "Ganga Polytechnic Robotics Club", "Ganga Polytechnic", "STEAM/University Robotics Labs", "DEL-OKH", [], "T", {"grant"}),
    ("A43", "Akash Mapping Drones Pvt. Ltd.", "Akash Mapping Drones", "Agri-Drones", "GGN-UV", [], "C", {"drone_repeat", "review"}),
    ("A44", "Sthira Medical Devices Pvt. Ltd.", "Sthira Medical Devices", "Medical Robotics", "PUN-HIN", [], "C", {"perception_gap"}),
    ("A45", "Tejas Mechatronics Pvt. Ltd.", "Tejas Mechatronics", "Factory Automation", "HYD-BAL", [], "C", set()),
    ("A46", "Marutham Agri Drones Pvt. Ltd.", "Marutham Agri Drones", "Agri-Drones", "CHE-GUI", [], "C", {"drone_repeat"}),
    ("A47", "Zenith Warehouse Systems Pvt. Ltd.", "Zenith Warehouse Systems", "Warehouse AMR", "BLR-EC", [], "C", {"estate_trap"}),
    ("A48", "Garuda Aerial Intelligence Pvt. Ltd.", "Garuda Aerial Intelligence", "Defense/Aerospace R&D", "BLR-YEL", ["DEL-OKH"], "C", {"hiring"}),
]

# key, name, vertical, hub, domain, list of (kind, days_ago, title, excerpt, confidence)
PROSPECTS = [
    ("P01", "Rudra Robotics Pvt. Ltd.", "Warehouse AMR", "BLR-BEL", "rudrarobotics.in", [("Funding", 21, "Rudra Robotics raises ₹18 Cr Seed round for warehouse AMR fleet", "Seed capital will fund 40 autonomous mobile robots built on Jetson-class edge compute for 3PL warehouses.", 0.91), ("Hiring", 12, "Rudra Robotics hiring ROS2 Navigation Engineers (Bengaluru)", "Role requires ROS2 Nav2, NVIDIA Isaac ROS and LiDAR SLAM experience.", 0.84)]),
    ("P02", "Anvaya Agritech Pvt. Ltd.", "Agri-Drones", "HYD-HIT", "anvayaagritech.com", [("Grant", 40, "Anvaya Agritech wins state agri-drone innovation grant", "Grant covers 25 spraying drones and on-board crop-health vision.", 0.86)]),
    ("P03", "Kshitij Aerospace Pvt. Ltd.", "Defense/Aerospace R&D", "BLR-YEL", "kshitijaero.in", [("Tender", 18, "Kshitij Aerospace shortlisted in ISR drone payload tender", "Tender asks for edge-AI payloads with 40+ TOPS onboard inference.", 0.82)]),
    ("P04", "Navya Cobots Pvt. Ltd.", "Factory Automation", "PUN-CHI", "navyacobots.com", [("Funding", 30, "Navya Cobots closes ₹42 Cr Series A", "Funds will scale cobot cell deployments across Chakan and Bhosari auto-component plants.", 0.93), ("Launch", 9, "Navya Cobots launches vision-guided palletizing cell", "Cell pairs a 6-DOF arm with stereo depth cameras.", 0.8)]),
    ("P05", "Prithvi Survey Drones Pvt. Ltd.", "Agri-Drones", "HYD-BAL", "prithvisurvey.in", [("Launch", 26, "Prithvi Survey Drones unveils long-range mapping UAV", "UAV uses brushless propulsion and RTK GPS for 120-acre per day surveys.", 0.78)]),
    ("P06", "Saarthi AMR Technologies Pvt. Ltd.", "Warehouse AMR", "NOI-59", "saarthiamr.com", [("Hiring", 7, "Saarthi AMR hiring Embedded Vision & Isaac Sim engineers", "Team building perception stack on Jetson Orin for intralogistics.", 0.81)]),
    ("P07", "Indraprastha Robotics Research Foundation", "STEAM/University Robotics Labs", "DEL-OKH", "irrf.org.in", [("Grant", 33, "DST grant funds new Indraprastha robotics teaching lab", "Grant sanctions 60 student robotics workstations and soldering benches.", 0.88)]),
    ("P08", "Vajra Defence Technologies Pvt. Ltd.", "Defense/Aerospace R&D", "GGN-UV", "vajradefence.in", [("Tender", 14, "Vajra Defence bids for counter-drone perception tender", "Requires LiDAR + thermal fusion on ruggedized edge compute.", 0.79), ("Hiring", 5, "Vajra Defence hiring Embedded Perception Engineers (Gurugram)", "Seeking CUDA, TensorRT and sensor-fusion experience.", 0.76)]),
    ("P09", "Aadhya MedBots Pvt. Ltd.", "Medical Robotics", "CHE-GUI", "aadhyamedbots.com", [("Funding", 45, "Aadhya MedBots raises ₹9 Cr Seed for rehab robotics", "Capital funds clinical pilots of a vision-assisted rehabilitation arm.", 0.85)]),
    ("P10", "Tattva Edge AI Pvt. Ltd.", "Factory Automation", "BLR-EC", "tattvaedge.ai", [("Hiring", 10, "Tattva Edge AI hiring NVIDIA Isaac & DeepStream engineers", "Building defect-inspection appliances on Jetson Orin NX.", 0.83)]),
    ("P11", "Kaustubh Automation Pvt. Ltd.", "Factory Automation", "PUN-BHO", "kaustubhautomation.in", [("Launch", 52, "Kaustubh Automation launches robotic welding cell", "Cell integrates cobots with seam-tracking cameras for MSME fabricators.", 0.74)]),
    ("P12", "Megh Drone Academy Trust", "STEAM/University Robotics Labs", "PUN-PIM", "meghdroneacademy.org", [("Grant", 28, "Megh Drone Academy receives skilling grant for drone pilot lab", "Grant funds 30 training drones and repair workbenches.", 0.8), ("Launch", 15, "Megh Drone Academy opens drone assembly lab for students", "Students will build quadcopters from motor packs and flight controllers.", 0.72)]),
]

TICKET_TEMPLATES = [
    ("RMA", "Jetson Orin NX carrier board RMA — boot loop after JetPack 6.1 flash"),
    ("Technical Escalation", "Jetson AGX Orin thermal throttling under sustained TensorRT load"),
    ("Delivery Delay", "LiDAR sensor consignment delayed at Bengaluru hub — 9 days overdue"),
    ("RMA", "Cobot arm joint-3 encoder fault on arrival"),
    ("Technical Escalation", "Arducam stereo calibration drift on Isaac ROS pipeline"),
    ("Delivery Delay", "Partial shipment: brushless motor packs short by 12 units"),
    ("RMA", "ESP32-S3 boards failing mic self-test (batch 2411)"),
    ("Technical Escalation", "Survey drone kit flight-controller firmware mismatch"),
]


def _rng() -> random.Random:
    return random.Random(SEED)


def _fmt_phone(rng: random.Random, digits: str) -> str:
    style = rng.randint(0, 3)
    if style == 0:
        return f"+91 {digits[:5]} {digits[5:]}"
    if style == 1:
        return f"0{digits[:5]}-{digits[5:]}"
    if style == 2:
        return f"+91-{digits}"
    return digits


def _slug(brand: str) -> str:
    return "".join(ch for ch in brand.lower() if ch.isalnum())


def _rand_date(rng: random.Random, start: date, end: date) -> date:
    return start + timedelta(days=rng.randint(0, (end - start).days))


def _conflict_pack(meta: dict[str, dict[str, Any]]) -> list[dict[str, Any]]:
    """Late enquiries that disagree with what is on file, one per kind of trouble. Hand-written and appended after
    the shuffled records, so no existing evidence number moves."""
    def rfq(no: int, key: str, name: str, hub: str, ago: int, sku: str, qty: int, **kw: Any) -> dict[str, Any]:
        h = HUBS[hub]
        d = (SYNTHETIC_REFERENCE_DATE - timedelta(days=ago)).isoformat()
        return {"source": "WEB_RFQ", "entity_label": key, "name": name, "city": h["city"], "area": h["area"], "state_code": h["state"], "pin": h["pin"], "event_date": d,
                "payload": {"rfq_no": f"RFQ-95{no:02d}", "status": "Open", "channel": "Website form", "items": [{"sku": sku, "name": CATALOG[sku]["name"], "qty": qty}],
                            "est_value": round(list_price(sku) * qty, 2)}, **kw}
    vayu = meta["A01"]["gstins"]["BLR-YEL"]
    return [
        # same company, new personal e-mail and new mobile: a person has to decide
        rfq(1, "A18", "Krishi Drone Works", "HYD-HIT", 6, "DRONE-SURVEY-KIT", 3, email="krishidrones.accounts@gmail.com", phone="+91 70000 00118", contact_name="Accounts desk"),
        rfq(2, "A22", "Swayam Mobility A.I.", "BLR-BEL", 9, "LIDAR-SS-2D3D", 4, email="swayam.purchase@yahoo.com", phone="+91 70000 00122", contact_name="Purchase desk"),
        rfq(3, "A43", "Akaash Maping Drones", "GGN-UV", 11, "TR-0615-BLDC-4PK", 40, email="akashmaps@gmail.com", phone="+91 70000 00143", contact_name="Store in-charge"),
        # misspelt name, one wrong digit in the PIN (560196 does not exist), nothing else to go on
        rfq(4, "A01", "Vaayu Autonomus Systems", "BLR-YEL", 2, "JETSON-ORIN-NX-16", 6) | {"pin": "560196"},
        # right company, one wrong character in the GSTIN
        rfq(5, "A01", "Vayu Autonomous Systems", "BLR-YEL", 4, "JETSON-AGX-ORIN-64", 1, gstin=corrupt_gstin(vayu, "digit"), email=f"stores@{meta['A01']['domain']}"),
        # looks like Garuda Aerial Intelligence, but the valid GSTIN carries another PAN: must never merge
        rfq(6, "X01", "Garuda Aerial Intelligence Services", "BLR-YEL", 5, "SIMA-DEVKIT-3", 2, gstin=make_gstin("29", "AAKCG4417L", "1"), email="garudaservices@gmail.com", phone="+91 70000 00148"),
        # nobody we know: has to stay unknown
        rfq(7, "X02", "Om Sai Enterprises", "PUN-BHO", 3, "RPI5-8G-IND", 25, email="omsai.ent@rediffmail.com", phone="+91 70000 00999"),
    ]


def _import_records(meta: dict[str, dict[str, Any]], asked: set[str]) -> list[dict[str, Any]]:
    """Invented customs entries for customers with no other news or enquiry, and for one company that is not a customer yet."""
    goods = [("LIDAR-SS-2D3D", "solid-state LiDAR sensors", 40), ("COBOT-6DOF-KIT", "robotic arms (6-DOF)", 6), ("JETSON-ORIN-NX-16", "Jetson Orin NX modules", 60),
             ("TR-0615-BLDC-4PK", "brushless motor packs", 500), ("ARDUCAM-STEREO-IND", "stereo camera kits", 35)]
    quiet = [(k, brand, hub, meta[k]["domain"]) for k, _, brand, _, hub, _, _, flags in ACCOUNTS if k not in asked and not set(flags) & {"funding", "hiring", "grant", "tender"}]
    who = quiet[1:13:3] + [(k, name, hub, domain) for k, name, _, hub, domain, _ in PROSPECTS[-1:]]
    out = []
    for i, ((key, name, hub, domain), (sku, words, qty)) in enumerate(zip(who, goods)):
        h, d = HUBS[hub], (SYNTHETIC_REFERENCE_DATE - timedelta(days=9 + 13 * i)).isoformat()
        out.append({"source": "PUBLIC_EVIDENCE", "entity_label": key, "name": name, "website": domain, "city": h["city"], "area": h["area"], "state_code": h["state"], "pin": h["pin"], "event_date": d,
                    "payload": {"kind": "Import", "title": f"{name} imports {qty} {words}", "excerpt": f"Customs entry: {qty} units of {words}, HSN {CATALOG[sku]['hsn']}, supplier outside India.",
                                "confidence": 0.78, "url": f"https://signals.synthetic-demo.example/import/{_slug(name)}-{d}"}})
    return out


def _add_order_details(records: list[dict[str, Any]]) -> None:
    """HSN on every invoice line, and separate billing and delivery addresses. Own random stream, so nothing else in the dataset moves."""
    rng = random.Random(SEED + 2)
    sites: dict[str, list[str]] = {}
    for r in records:
        if r["source"] != "ERP_GST_INVOICE":
            continue
        p = r["payload"]
        p["lines"] = [{**ln, "hsn": CATALOG[ln["sku"]]["hsn"]} for ln in p["lines"]]
        p["bill_to"] = {k: r[k] for k in ("city", "area", "state_code", "pin")}
        near = [k for k, h in HUBS.items() if h["state"] == r["state_code"] and h["pin"] != r["pin"]]
        mine = sites.setdefault(f"{r['entity_label']}/{r['state_code']}", rng.sample(near, min(len(near), rng.choice([0, 1, 1, 2]))))
        h = HUBS[rng.choice(mine)] if mine and rng.random() < 0.6 else None
        p["ship_to"] = {"city": h["city"], "area": h["area"], "state_code": h["state"], "pin": h["pin"]} if h else dict(p["bill_to"])


def generate(rng: random.Random | None = None) -> dict[str, Any]:
    random.seed(SEED)
    rng = rng or _rng()
    records: list[dict[str, Any]] = []
    traps: list[tuple[str, str, str]] = []  # (entity_a, entity_b, case) -> expanded later
    special: dict[str, list[int]] = {}

    def add(rec: dict[str, Any]) -> int:
        base = {k: None for k in ("name", "gstin", "email", "phone", "city", "area", "state_code", "pin",
                                   "contact_name", "contact_title", "vertical", "website", "event_date")}
        base.update(rec)
        base.setdefault("payload", {})
        records.append(base)
        return len(records) - 1

    used_phones: set[str] = set()

    def new_phone() -> str:
        while True:
            d = rng.choice("6789") + "".join(rng.choice("0123456789") for _ in range(9))
            if d not in used_phones:
                used_phones.add(d)
                return d

    start, end = date(2025, 1, 6), date(2026, 12, 4)
    inv_counter = 1
    tkt_counter = 1
    rfq_counter = 1
    freemail_trap_idx: list[int] = []
    reseller_trap_idx: list[int] = []
    entity_meta: dict[str, dict[str, Any]] = {}

    for key, legal, brand, vertical, hub_key, branches, status, flags in ACCOUNTS:
        hub = HUBS[hub_key]
        pan = make_pan(rng, status, brand[0])
        tld = rng.choice([".in", ".com", ".co.in"])
        domain = _slug(brand)[:18] + tld
        if key == "A01":
            domain = "vayuautonomous.in"
        branch_hubs = [hub_key] + branches
        gstins = {hk: make_gstin(HUBS[hk]["state"], pan, "1") for hk in branch_hubs}
        for g in gstins.values():
            assert is_valid_gstin(g)
        phone = new_phone()
        contacts = []
        for _ in range(rng.randint(2, 3)):
            fn, ln = rng.choice(FIRST), rng.choice(LAST)
            contacts.append({"name": f"{fn} {ln}", "title": rng.choice(TITLES),
                             "email": f"{fn.lower()}.{ln.lower()}@{domain}"})
        entity_meta[key] = {"pan": pan, "domain": domain, "gstins": gstins, "phone": phone, "hub": hub_key}

        # ---------------- CRM_MASTER
        crm_gstin = gstins[hub_key] if rng.random() < 0.7 else None
        if "typo_crm" in flags:
            mode = {"A02": "checksum", "A13": "pos14", "A38": "digit"}.get(key, "checksum")
            crm_gstin = corrupt_gstin(gstins[hub_key], mode)
        crm_name = legal if rng.random() < 0.5 else legal.replace("Pvt. Ltd.", "Private Limited")
        idx = add({"source": "CRM_MASTER", "entity_label": key, "name": crm_name, "gstin": crm_gstin,
                   "email": contacts[0]["email"], "phone": _fmt_phone(rng, phone), "city": hub["city"],
                   "area": hub["area"], "state_code": hub["state"], "pin": hub["pin"],
                   "contact_name": contacts[0]["name"], "contact_title": contacts[0]["title"],
                   "vertical": vertical, "website": domain,
                   "event_date": _rand_date(rng, date(2025, 1, 6), date(2025, 6, 30)).isoformat(),
                   "payload": {"account_owner": rng.choice(["Rhea (KA Inside Sales)", "Imran (West Enterprise)", "Kiran (South Key Accounts)", "Neha (North Enterprise)"]),
                               "lifecycle": "Customer", "contacts": contacts}})
        special.setdefault(key, []).append(idx)
        if "drift" in flags:
            drift_name = {"A01": "Vayu Autonomy Labs (BLR)", "A02": "Kinetix Warehouse Robotics Labs",
                          "A05": "Prakriti Agri Tech Drones", "A06": "Trinetra Vision Pvt Ltd"}[key]
            c = contacts[1]
            didx = add({"source": "CRM_MASTER", "entity_label": key, "name": drift_name, "gstin": None,
                        "email": c["email"], "phone": None, "city": hub["city"], "area": hub["area"],
                        "state_code": hub["state"], "pin": hub["pin"], "contact_name": c["name"],
                        "contact_title": c["title"], "vertical": vertical, "website": domain,
                        "event_date": _rand_date(rng, date(2025, 7, 1), date(2026, 3, 31)).isoformat(),
                        "payload": {"account_owner": "Duplicate created by marketing import", "lifecycle": "Prospect", "contacts": [c], "drift_of": crm_name}})
            entity_meta[key]["drift_idx"] = didx

        # ---------------- ERP_GST_INVOICE
        pool = list(VERTICAL_POOL[vertical])
        if "nano_only" in flags:
            pool = [s for s in pool if s not in ("JETSON-ORIN-NX-16", "JETSON-AGX-ORIN-64")]
            if "JETSON-ORIN-NANO-SUPER" not in pool:
                pool.append("JETSON-ORIN-NANO-SUPER")
        if "perception_gap" in flags:
            pool = [s for s in pool if s not in ("ARDUCAM-STEREO-IND", "LIDAR-SS-2D3D")]
            if not any(s.startswith("JETSON") or s == "COBOT-6DOF-KIT" for s in pool):
                pool.append("JETSON-ORIN-NX-16")
        if vertical == "STEAM/University Robotics Labs":
            pool = [s for s in pool if s != "SVC-BUILDBOX"]
        erp_idx: list[int] = []
        for bi, bh in enumerate(branch_hubs):
            n_inv = (rng.randint(1, 2) if bi == 0 else 1) + (1 if "big" in flags and bi == 0 else 0)
            if "drone_repeat" in flags and bi == 0:
                n_inv = max(n_inv, 2)
            for _ in range(n_inv):
                k = rng.randint(1, 3)
                skus = rng.sample(pool, min(k, len(pool)))
                if "nano_only" in flags and "JETSON-ORIN-NANO-SUPER" not in skus and rng.random() < 0.6:
                    skus.append("JETSON-ORIN-NANO-SUPER")
                if "drone_repeat" in flags:
                    skus.append(rng.choice(["TR-0615-BLDC-4PK", "DRONE-SURVEY-KIT"]))
                skus = list(dict.fromkeys(skus))
                if "perception_gap" in flags:
                    skus = [s for s in skus if s not in ("ARDUCAM-STEREO-IND", "LIDAR-SS-2D3D")]
                    if not skus:
                        skus = ["JETSON-ORIN-NX-16"]
                lines = []
                for s in skus:
                    lo, hi = QTY_RANGE[s]
                    q = rng.randint(lo, hi)
                    if "big" in flags and CATALOG[s]["price"] < 100000:
                        q = q * 2
                    lines.append({"sku": s, "name": CATALOG[s]["name"], "qty": q, "unit_price": CATALOG[s]["price"],
                                  "amount": round(q * CATALOG[s]["price"], 2), "category": CATALOG[s]["category"]})
                amt = round(sum(ln["amount"] for ln in lines), 2)
                d = _rand_date(rng, start, end)
                age = (SYNTHETIC_REFERENCE_DATE - d).days
                pay = "Paid" if age > 75 else rng.choice(["Paid", "Paid", "Due", "Overdue"] if age > 30 else ["Due", "Paid"])
                bhub = HUBS[bh]
                erp_name = legal.upper().replace("PVT. LTD.", "PRIVATE LIMITED") if rng.random() < 0.6 else legal
                inv_no = f"TR/INV/{'25-26' if d < date(2026, 4, 1) else '26-27'}/{inv_counter:04d}"
                inv_counter += 1
                i = add({"source": "ERP_GST_INVOICE", "entity_label": key, "name": erp_name, "gstin": gstins[bh],
                         "email": f"accounts@{domain}", "phone": None, "city": bhub["city"], "area": bhub["area"],
                         "state_code": bhub["state"], "pin": bhub["pin"], "vertical": None,
                         "event_date": d.isoformat(),
                         "payload": {"invoice_no": inv_no, "lines": lines, "amount": amt, "payment_status": pay,
                                     "place_of_supply": HUBS[bh]["state"], "branch": f"{bhub['city']} — {bhub['area']}"}})
                erp_idx.append(i)
        entity_meta[key]["erp_idx"] = erp_idx

        # ---------------- SUPPORT_TICKET
        n_t = 0
        if "critical_ticket" in flags or "high_ticket" in flags:
            n_t = 2
        elif rng.random() < 0.35:
            n_t = 1
        for t in range(n_t):
            cat, subj = rng.choice(TICKET_TEMPLATES)
            if t == 0 and "critical_ticket" in flags:
                sev, st = "Critical", "Open"
                cat, subj = "RMA", "Jetson Orin NX carrier board RMA — boot loop after JetPack 6.1 flash (fleet down)"
                d = SYNTHETIC_REFERENCE_DATE - timedelta(days=rng.randint(4, 12))
            elif t == 0 and "high_ticket" in flags:
                sev, st = "High", "Open"
                cat, subj = "RMA", "Jetson Orin Nano carrier board RMA — 3 units with USB-C power negotiation failure"
                d = SYNTHETIC_REFERENCE_DATE - timedelta(days=rng.randint(6, 15))
            else:
                sev = rng.choice(["Low", "Medium", "Medium", "High"])
                st = "Resolved"
                d = _rand_date(rng, start, date(2026, 9, 30))
            c = rng.choice(contacts)
            add({"source": "SUPPORT_TICKET", "entity_label": key, "name": brand, "gstin": None,
                 "email": c["email"], "phone": None, "city": hub["city"], "area": hub["area"],
                 "state_code": hub["state"], "pin": hub["pin"], "contact_name": c["name"], "contact_title": c["title"],
                 "event_date": d.isoformat(),
                 "payload": {"ticket_no": f"TKT-{24000 + tkt_counter}", "category": cat, "subject": subj,
                             "severity": sev, "status": st, "sla_hours": {"Critical": 4, "High": 24, "Medium": 72, "Low": 120}[sev]}})
            tkt_counter += 1

        # ---------------- WEB_RFQ
        rfq_specs: list[dict[str, Any]] = []
        if "freemail_trap" in flags:
            rfq_specs.append({"email": "procurement@gmail.com", "gstin": gstins[hub_key], "phone": None, "trap": "freemail"})
        if "reseller_trap" in flags:
            rfq_specs.append({"email": "orders@robokart-distribution.in", "gstin": gstins[hub_key], "phone": "9845012345", "trap": "reseller"})
        if "review" in flags:
            fn, ln = rng.choice(FIRST), rng.choice(LAST)
            rfq_specs.append({"email": f"{fn.lower()}{ln.lower()[:3]}{rng.randint(10, 99)}@gmail.com", "gstin": None,
                              "phone": phone, "trap": "review", "contact": f"{fn} {ln}"})
        if "typo_rfq" in flags:
            rfq_specs.append({"email": contacts[-1]["email"], "gstin": corrupt_gstin(gstins[hub_key], "checksum" if key == "A06" else "pos14"),
                              "phone": None, "trap": "typo"})
        if not rfq_specs and rng.random() < 0.25:
            rfq_specs.append({"email": contacts[-1]["email"], "gstin": None, "phone": None, "trap": None})
        for spec in rfq_specs:
            skus = rng.sample(VERTICAL_POOL[vertical], 2)
            name = brand
            if spec["trap"] == "review":
                # typo'd company name captured from a web form
                name = brand.replace("ility", "ilty").replace("Drone", "Drones").replace("Mapping", "Maping")
            status_ = rng.choice(["Open", "Quoted", "Abandoned BOM"]) if spec["trap"] != "review" else "Open"
            d = SYNTHETIC_REFERENCE_DATE - timedelta(days=rng.randint(3, 60))
            i = add({"source": "WEB_RFQ", "entity_label": key, "name": name, "gstin": spec["gstin"],
                     "email": spec["email"], "phone": _fmt_phone(rng, spec["phone"]) if spec["phone"] else None,
                     "city": hub["city"], "area": hub["area"], "state_code": hub["state"], "pin": hub["pin"],
                     "contact_name": spec.get("contact") or rng.choice(contacts)["name"], "event_date": d.isoformat(),
                     "payload": {"rfq_no": f"RFQ-{9100 + rfq_counter}", "status": status_,
                                 "items": [{"sku": s, "name": CATALOG[s]["name"], "qty": rng.randint(*QTY_RANGE[s])} for s in skus],
                                 "est_value": round(sum(CATALOG[s]["price"] * QTY_RANGE[s][1] for s in skus), 2),
                                 "channel": "Reseller: RoboKart Distribution" if spec["trap"] == "reseller" else "thinkrobotics web form"}})
            rfq_counter += 1
            if spec["trap"] == "freemail":
                freemail_trap_idx.append(i)
            elif spec["trap"] == "reseller":
                reseller_trap_idx.append(i)

        # ---------------- PUBLIC_EVIDENCE for existing accounts
        pub: list[tuple[str, int, str, str, float]] = []
        if "funding" in flags:
            amt = rng.choice(["₹24 Cr Series A", "₹11 Cr Seed", "₹65 Cr Series B", "₹32 Cr Series A"])
            pub.append(("Funding", rng.randint(10, 60), f"{brand} raises {amt}", f"{brand} will use the capital to move its robotics platform from pilot to production deployments across India.", 0.9))
        if "hiring" in flags:
            pub.append(("Hiring", rng.randint(4, 40), f"{brand} hiring ROS2 & NVIDIA Isaac engineers", "Openings for ROS2 navigation, Isaac ROS perception and embedded vision on Jetson Orin.", 0.82))
        if "grant" in flags:
            pub.append(("Grant", rng.randint(15, 80), f"{brand} receives DST robotics lab grant", "Grant sanctions a new robotics teaching lab with student kits, SBCs and soldering benches.", 0.87))
        if "tender" in flags:
            pub.append(("Tender", rng.randint(10, 50), f"{brand} qualifies for industrial automation tender", "Tender scope includes edge-AI compute, LiDAR perception and custom PCB stacks.", 0.8))
        for kind, ago, title, excerpt, conf in pub:
            d = SYNTHETIC_REFERENCE_DATE - timedelta(days=ago)
            add({"source": "PUBLIC_EVIDENCE", "entity_label": key, "name": brand, "website": domain,
                 "city": hub["city"], "area": hub["area"], "state_code": hub["state"], "pin": hub["pin"],
                 "event_date": d.isoformat(),
                 "payload": {"kind": kind, "title": title, "excerpt": excerpt, "confidence": conf,
                             "url": f"https://signals.synthetic-demo.example/{kind.lower()}/{_slug(brand)}-{d.isoformat()}"}})

    # ---------------- prospects (net-new, public evidence only)
    for key, name, vertical, hub_key, domain, events in PROSPECTS:
        hub = HUBS[hub_key]
        for kind, ago, title, excerpt, conf in events:
            d = SYNTHETIC_REFERENCE_DATE - timedelta(days=ago)
            add({"source": "PUBLIC_EVIDENCE", "entity_label": key, "name": name, "website": domain,
                 "city": hub["city"], "area": hub["area"], "state_code": hub["state"], "pin": hub["pin"],
                 "vertical": vertical, "event_date": d.isoformat(),
                 "payload": {"kind": kind, "title": title, "excerpt": excerpt, "confidence": conf,
                             "url": f"https://signals.synthetic-demo.example/{kind.lower()}/{_slug(name)}-{d.isoformat()}"}})

    # ---------------- shuffle into raw arrival order and assign ids
    order = list(range(len(records)))
    rng.shuffle(order)
    rid_of: dict[int, str] = {}
    out: list[dict[str, Any]] = []
    for seq, oi in enumerate(order, start=1):
        rid = f"SRC-{seq:04d}"
        rid_of[oi] = rid
        rec = dict(records[oi])
        rec["record_id"] = rid
        rec["seq"] = seq
        out.append(rec)
    blank = {k: None for k in records[0]}
    for rec in _conflict_pack(entity_meta):
        oi, seq = len(records), len(records) + 1
        records.append({**blank, **rec})
        rid_of[oi] = f"SRC-{seq:04d}"
        out.append({**records[oi], "record_id": rid_of[oi], "seq": seq})

    for rec in _import_records(entity_meta, {r["entity_label"] for r in records if r["source"] == "WEB_RFQ"}):
        oi, seq = len(records), len(records) + 1
        records.append({**blank, **rec})
        rid_of[oi] = f"SRC-{seq:04d}"
        out.append({**records[oi], "record_id": rid_of[oi], "seq": seq})
    _add_order_details(out)

    # ---------------- ground truth pairs
    by_entity: dict[str, list[str]] = {}
    for oi, rec in enumerate(records):
        by_entity.setdefault(rec["entity_label"], []).append(rid_of[oi])
    gt: dict[tuple[str, str], tuple[str, str]] = {}
    src_of = {rid_of[i]: r for i, r in enumerate(records)}

    def put(a: str, b: str, label: str, case: str) -> None:
        a, b = sorted((a, b))
        if (a, b) not in gt or case != "SAME_ENTITY":
            gt[(a, b)] = (label, case)

    for ent, rids in by_entity.items():
        for a, b in combinations(rids, 2):
            put(a, b, "match", "SAME_ENTITY")
        meta = entity_meta.get(ent)
        if meta:
            erp = [rid_of[i] for i in meta["erp_idx"]]
            for a, b in combinations(erp, 2):
                if src_of[a]["state_code"] != src_of[b]["state_code"]:
                    put(a, b, "match", "MULTI_STATE_BRANCH")
            if "drift_idx" in meta:
                d = rid_of[meta["drift_idx"]]
                for r in rids:
                    if r != d and src_of[r]["source"] == "CRM_MASTER":
                        put(d, r, "match", "NAME_DRIFT")
        for r in rids:
            g = src_of[r]["gstin"]
            if g and not is_valid_gstin(g):
                for o in rids:
                    if o != r:
                        put(r, o, "match", "TYPO_GSTIN_QUARANTINE")
    # negative traps
    for hub_key in ("PUN-BHO", "BLR-EC"):
        ents = [k for k, _, _, _, hk, _, _, fl in ACCOUNTS if hk == hub_key]
        for ea, eb in combinations(ents, 2):
            for a in by_entity[ea]:
                for b in by_entity[eb]:
                    if src_of[a]["source"] in ("CRM_MASTER", "ERP_GST_INVOICE") and src_of[b]["source"] in ("CRM_MASTER", "ERP_GST_INVOICE"):
                        put(a, b, "nonmatch", "SHARED_ESTATE_NEGATIVE")
    for group, case in ((freemail_trap_idx, "SHARED_FREEMAIL_NEGATIVE"), (reseller_trap_idx, "RESELLER_NEGATIVE")):
        for a, b in combinations([rid_of[i] for i in group], 2):
            put(a, b, "nonmatch", case)

    for ea, eb in (("X01", "A48"),):
        for a in by_entity[ea]:
            for b in by_entity[eb]:
                put(a, b, "nonmatch", "SAME_NAME_OTHER_PAN_NEGATIVE")

    gt_rows = [(a, b, lab, case) for (a, b), (lab, case) in sorted(gt.items())]
    return {"records": out, "ground_truth": gt_rows, "entity_meta": entity_meta}


def seed_database(conn) -> dict[str, int]:
    data = generate()
    conn.execute("DELETE FROM raw_records")
    conn.execute("DELETE FROM ground_truth_pairs")
    conn.executemany(
        """INSERT INTO raw_records(record_id, seq, source, entity_label, name, gstin, email, phone, city, area,
           state_code, pin, contact_name, contact_title, vertical, website, event_date, payload, ingested, origin,
           external_id, ingested_at)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,0,'synthetic',?,?)""",
        [(r["record_id"], r["seq"], r["source"], r["entity_label"], r["name"], r["gstin"], r["email"], r["phone"],
          r["city"], r["area"], r["state_code"], r["pin"], r["contact_name"], r["contact_title"], r["vertical"],
          r["website"], r["event_date"], json.dumps(r["payload"], ensure_ascii=False), r["record_id"],
          SYNTHETIC_REFERENCE_DATE.isoformat()) for r in data["records"]],
    )
    conn.executemany("INSERT INTO ground_truth_pairs(rec_a, rec_b, label, case_type) VALUES (?,?,?,?)", data["ground_truth"])
    from . import web_sessions
    visits = web_sessions.seed(conn, data)
    conn.commit()
    return {"web_sessions": visits, "records": len(data["records"]), "ground_truth_pairs": len(data["ground_truth"])}


def demo_presets() -> list[dict[str, Any]]:
    """Judge demo payloads for the Live Ingestion Sandbox (derived from the seeded universe)."""
    data = generate()
    meta = data["entity_meta"]
    vayu = meta["A01"]
    pragati, chakra = meta["A20"], meta["A30"]
    # pick a Jetson Orin Nano buyer (no NX/AGX) with NO existing funding/hiring trigger
    target_key = "A07"
    for key, *_rest in ACCOUNTS:
        recs = [r for r in data["records"] if r["entity_label"] == key]
        skus = {l["sku"] for r in recs if r["source"] == "ERP_GST_INVOICE" for l in r["payload"]["lines"]}
        trig = any(r["source"] == "PUBLIC_EVIDENCE" and r["payload"]["kind"] in ("Funding", "Hiring") for r in recs)
        crit = any(r["source"] == "SUPPORT_TICKET" and r["payload"]["severity"] == "Critical" and r["payload"]["status"] != "Resolved" for r in recs)
        if "JETSON-ORIN-NANO-SUPER" in skus and not ({"JETSON-ORIN-NX-16", "JETSON-AGX-ORIN-64"} & skus) and not trig and not crit:
            target_key = key
            break
    nimbus = meta[target_key]
    tgt = next(a for a in ACCOUNTS if a[0] == target_key)
    tgt_brand, tgt_hub = tgt[2], HUBS[tgt[4]]
    tel_gstin = make_gstin("33", vayu["pan"], "1")  # Tamil Nadu branch, same PAN
    today = SYNTHETIC_REFERENCE_DATE.isoformat()
    return [
        {
            "id": "multi_state_pan",
            "title": "Multi-State PAN Branch Match",
            "description": "A first-ever Tamil Nadu (33) invoice for Vayu's new Chennai plant. Same 10-char PAN as the Bengaluru HQ GSTIN → links as a new GSTIN_BRANCH of the same Corporate Account.",
            "records": [{
                "source": "ERP_GST_INVOICE", "name": "VAYU AUTONOMOUS SYSTEMS PRIVATE LIMITED", "gstin": tel_gstin,
                "email": f"accounts@{vayu['domain']}", "city": "Chennai", "area": "Guindy", "state_code": "33", "pin": "600032",
                "event_date": today,
                "payload": {"invoice_no": "TR/INV/26-27/9001", "amount": 343000.0, "payment_status": "Due",
                            "lines": [{"sku": "JETSON-ORIN-NX-16", "name": CATALOG["JETSON-ORIN-NX-16"]["name"], "qty": 4, "unit_price": 68500.0, "amount": 274000.0, "category": "Edge AI Compute"},
                                      {"sku": "ARDUCAM-STEREO-IND", "name": CATALOG["ARDUCAM-STEREO-IND"]["name"], "qty": 2, "unit_price": 18900.0, "amount": 37800.0, "category": "Vision & LiDAR"},
                                      {"sku": "ESP32-S3-AI-MIC", "name": CATALOG["ESP32-S3-AI-MIC"]["name"], "qty": 12, "unit_price": 2450.0, "amount": 29400.0, "category": "Dev Boards & Displays"}]},
            }],
        },
        {
            "id": "freemail_trap",
            "title": "Shared-Freemail Over-Merge Trap",
            "description": "Two new RFQs from different Pune buyers both submitted via procurement@gmail.com. Freemail is blacklisted and their valid GSTINs carry different PANs → hard-blocked, no mega-cluster.",
            "records": [
                {"source": "WEB_RFQ", "name": "Pragati Factory Automation", "gstin": pragati["gstins"]["PUN-CHI"], "email": "procurement@gmail.com",
                 "city": "Pune", "area": "Chinchwad East", "state_code": "27", "pin": "411019", "event_date": today,
                 "payload": {"rfq_no": "RFQ-DEMO-1", "status": "Open", "items": [{"sku": "COBOT-6DOF-KIT", "name": CATALOG["COBOT-6DOF-KIT"]["name"], "qty": 1}], "est_value": 345000.0}},
                {"source": "WEB_RFQ", "name": "Chakra Cobotics", "gstin": chakra["gstins"]["PUN-PIM"], "email": "procurement@gmail.com",
                 "city": "Pune", "area": "Pimpri", "state_code": "27", "pin": "411018", "event_date": today,
                 "payload": {"rfq_no": "RFQ-DEMO-2", "status": "Open", "items": [{"sku": "LIDAR-SS-2D3D", "name": CATALOG["LIDAR-SS-2D3D"]["name"], "qty": 2}], "est_value": 85000.0}},
            ],
        },
        {
            "id": "funding_hiring",
            "title": "New Funding + ROS2 Hiring Signal",
            "description": f"Fresh Series A news and a ROS2 hiring post for {tgt_brand} (Jetson Orin Nano buyer, no production modules yet) → fires a Prototyping-to-Production Next-Need Signal.",
            "records": [
                {"source": "PUBLIC_EVIDENCE", "name": tgt_brand, "website": nimbus["domain"], "city": tgt_hub["city"], "area": tgt_hub["area"],
                 "state_code": tgt_hub["state"], "pin": tgt_hub["pin"], "event_date": today,
                 "payload": {"kind": "Funding", "title": f"{tgt_brand} raises ₹38 Cr Series A to scale production fleets", "excerpt": "Capital earmarked for moving robot fleets from pilot to production across Indian sites.", "confidence": 0.92, "url": f"https://signals.synthetic-demo.example/funding/{_slug(tgt_brand)}-series-a"}},
                {"source": "PUBLIC_EVIDENCE", "name": tgt_brand, "website": nimbus["domain"], "city": tgt_hub["city"], "area": tgt_hub["area"],
                 "state_code": tgt_hub["state"], "pin": tgt_hub["pin"], "event_date": today,
                 "payload": {"kind": "Hiring", "title": f"{tgt_brand} hiring 6 ROS2 Nav2 engineers", "excerpt": "ROS2 Nav2, Isaac ROS and Jetson Orin production bring-up experience required.", "confidence": 0.85, "url": f"https://signals.synthetic-demo.example/hiring/{_slug(tgt_brand)}-ros2"}},
            ],
        },
    ]
