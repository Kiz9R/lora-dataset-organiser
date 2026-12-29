import os

SCRIPT_DIR = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ASSET_DIR = os.path.join(SCRIPT_DIR, "asset")
CAPTIONS_DIR = os.path.join(SCRIPT_DIR, "caption Files")
DATASET_DIR = os.path.join(SCRIPT_DIR, "dataset")
IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".bmp", ".webp"}
