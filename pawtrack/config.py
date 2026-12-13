import os
import re
from decimal import Decimal
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(BASE_DIR / ".env")

DATA_DIR = BASE_DIR / "data"
QR_DIR = BASE_DIR / "static" / "qr"
IMG_DIR = BASE_DIR / "static" / "img"
UPLOAD_DIR = BASE_DIR / "static" / "uploads" / "inventory"
ANIMAL_PHOTO_DIR = BASE_DIR / "static" / "uploads" / "animals"
SEED_DIR = BASE_DIR / "seed_assets"

SPECIES_CHOICES = ["Dog", "Cat", "Rabbit", "Bird", "Other"]
SEX_CHOICES = ["Male", "Female", "Unknown"]
OWNERSHIP_CHOICES = ["Owned", "Stray"]
CATEGORIES = ["Vaccines", "Medicines", "Medical Supplies", "Equipment",
              "Cleaning Supplies", "Animal Supplies", "Other"]
NOTIFY_TYPES = ["Upcoming Vaccination", "Due Today", "Overdue Vaccination",
                "Vaccination Updated", "Test Email"]
VACCINE_SUGGESTIONS = ["Anti-Rabies", "5-in-1 (DHPP)", "FVRCP", "Bordetella",
                       "Leptospirosis", "Feline Leukemia (FeLV)", "Deworming"]
VACCINE_TYPES = ["Rabies", "Combination (DHPP)", "Feline combination (FVRCP)", "Bordetella",
                 "Leptospirosis", "Feline Leukemia (FeLV)", "Other"]
MAX_IMAGE_BYTES = 100 * 1024 * 1024
MAX_QTY = 1_000_000
IMAGE_EXTS = {"png", "jpg", "jpeg", "gif", "webp"}

ID_TYPES = ["Philippine National ID", "Driver's License", "Passport", "UMID"]
FACE_MATCH_THRESHOLD = float(os.getenv("FACE_MATCH_THRESHOLD", "0.45"))

ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,30}$")
USERNAME_RE = re.compile(r"^[A-Za-z0-9_.-]{3,30}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")

UP_TO_DATE = {"Vaccinated", "Upcoming", "Due Today"}

DEFAULT_SETTINGS = {
    "reminder_days": 7,
    "expiry_warning_days": 30,
    "email_enabled": True,
    "public_base_url": "",
    "sample_loaded": False,
    "animal_counter": 0,
    "clinic": {"name": "Light Animal Clinic", "address": "Naga City, Camarines Sur",
               "phone": "", "email": ""},
}

DEFAULT_FILES = {
    "animals": [], "vaccinations": [], "users": [], "notifications": [],
    "inventory": [], "inventory_transactions": [], "settings": {},
    "pos_sales": [], "pos_services": [],
    "notification_reads": {},
}

CASHIER_USERNAME, CASHIER_PASSWORD = "Cashier", "Cashier_01"
STAFF_USERNAME, STAFF_PASSWORD = "Staff_01", "password"

PAYMENT_METHODS = ["Cash", "E-Wallet", "Bank Transfer"]
VAT_RATE = Decimal("0.12")
VAT_PERCENT = 12
MAX_SALE_LINES = 60
MAX_SALE_QTY = 9999
SAMPLE_PRICES = {"Amoxicillin 250mg": 20, "Ivermectin Injection": 380, "Disposable Syringe 3 mL": 12,
                 "Surgical Gloves": 300, "Digital Thermometer": 280, "Disinfectant 1L": 220,
                 "Dog Food 5kg": 950}
SAMPLE_SERVICES = [("Consultation", 350), ("Deworming", 250), ("Nail trimming", 150),
                   ("Grooming (small pet)", 400)]

DB_NAME = os.getenv("DB_NAME", "").strip()
