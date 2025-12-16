import os
from dotenv import load_dotenv

load_dotenv()

# LLM Configuration
GEMINI_MODEL_NAME = os.getenv("GEMINI_MODEL_NAME", "models/gemini-2.0-flash-exp")
GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")

# App Configuration
MONGO_URI = os.getenv("MONGO_URI", "mongodb://admin:password@mongodb:27017/")
DB_NAME = os.getenv("DB_NAME", "resume_builder")
