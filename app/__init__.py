# Read settings from a .env file in the project folder if there is one.
# Real environment variables win over the file.
from dotenv import load_dotenv

load_dotenv()
