import os
from dotenv import load_dotenv
load_dotenv()

class Config:
    S4_DESTINATION = os.getenv("S4_DESTINATION", "S4Q-NON-PROD-100")
    RULEBOOK_PATH  = os.getenv("RULEBOOK_PATH", "data/rulebook.pdf")
    CSV_PATH       = os.getenv("CSV_PATH", "data/po_data.csv")
    SMTP_SERVER    = "smtp.gmail.com"
    SMTP_PORT      = 587
    EMAIL_USER     = os.getenv("EMAIL_USER")
    EMAIL_PASS     = os.getenv("EMAIL_PASS")
    EMAIL_RECEIVER = os.getenv("EMAIL_RECEIVER")
