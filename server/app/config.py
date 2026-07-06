import os

from dotenv import load_dotenv

load_dotenv()

ADMIN_API_KEY = os.getenv('ADMIN_API_KEY', 'change-me-admin-key')
ENROLLMENT_TOKEN = os.getenv('ENROLLMENT_TOKEN', 'change-me-enrollment-token')
DATABASE_PATH = os.getenv('DATABASE_PATH', os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'looper.db'))
COMMAND_TIMEOUT_SECONDS = float(os.getenv('COMMAND_TIMEOUT_SECONDS', '10'))
MEDIA_DIR = os.getenv('MEDIA_DIR', os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'data', 'media'))
PAIRING_CODE_TTL_SECONDS = int(os.getenv('PAIRING_CODE_TTL_SECONDS', '600'))
