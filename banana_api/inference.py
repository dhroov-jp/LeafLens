"""
Model loading and inference helpers
- Loads HybridCNNViT weights, prepares transforms, and returns class confidences.
- Railway / Docker safe (CPU-only, absolute paths, atomic downloads)
"""

import os
import urllib.request
import time
import torch
from torchvision import transforms
from PIL import Image
from model import HybridCNNViT
import torch.nn.functional as F

# ----------------------------
# Runtime Configuration
# ----------------------------
torch.set_num_threads(1)  # Prevent CPU thread thrashing on Railway

DEVICE = torch.device("cpu")
NUM_CLASSES = 9

BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# Allow override via environment (Railway / Docker friendly)
CHECKPOINT_PATH = os.environ.get(
    "MODEL_PATH",
    os.path.join(BASE_DIR, "best_model.pth")
)
CHECKPOINT_URL = os.environ.get("MODEL_URL")

CLASS_NAMES = [
    "Anthracnose",
    "Banana Fruit-Scarring Beetle",
    "Banana Skipper Damage",
    "Banana Split Peel",
    "Black and Yellow Sigatoka",
    "Chewing insect damage on banana leaf",
    "Healthy Banana",
    "Healthy Banana leaf",
    "Panama Wilt Disease",
]

# ----------------------------
# Inference Transform
# ----------------------------
base_inference_transform = transforms.Compose([
    transforms.Resize((224, 224)),
    transforms.ToTensor(),
    transforms.Normalize([0.5, 0.5, 0.5], [0.5, 0.5, 0.5])
])

# ----------------------------
# Checkpoint Handling
# ----------------------------
def _ensure_checkpoint_available():
    """
    Ensure the checkpoint exists locally.
    If missing and MODEL_URL is provided, download atomically.
    """
    if os.path.exists(CHECKPOINT_PATH):
        return CHECKPOINT_PATH

    if not CHECKPOINT_URL:
        raise FileNotFoundError(
            f"Checkpoint not found at {CHECKPOINT_PATH} "
            "and MODEL_URL is not provided."
        )

    os.makedirs(os.path.dirname(CHECKPOINT_PATH) or ".", exist_ok=True)
    tmp_path = CHECKPOINT_PATH + ".tmp"

    print(f"Downloading model checkpoint from {CHECKPOINT_URL}...")
    try:
        with urllib.request.urlopen(CHECKPOINT_URL) as resp, open(tmp_path, "wb") as out:
            total = int(resp.headers.get("Content-Length", 0)) or None
            downloaded = 0
            chunk_size = 1024 * 1024  # 1 MB chunks

            while True:
                data = resp.read(chunk_size)
                if not data:
                    break
                out.write(data)
                downloaded += len(data)
                if total:
                    pct = (downloaded / total) * 100
                    print(
                        f"Downloaded {downloaded / 1_048_576:.1f} MB / "
                        f"{total / 1_048_576:.1f} MB ({pct:.1f}%)",
                        end="\r",
                    )

        os.replace(tmp_path, CHECKPOINT_PATH)
        print("\nModel download complete.")

    except Exception as e:
        if os.path.exists(tmp_path):
            os.remove(tmp_path)
        raise RuntimeError(f"Failed to download checkpoint: {e}")

    return CHECKPOINT_PATH

# ----------------------------
# Model Loading
# ----------------------------
def load_model():
    """
    Instantiate the model and load weights once at startup.
    """
    ckpt_path = _ensure_checkpoint_available()
    print(f"Loading model from {ckpt_path} on {DEVICE}...")

    model = HybridCNNViT(NUM_CLASSES).to(DEVICE)
    checkpoint = torch.load(ckpt_path, map_location=DEVICE)

    # Support both raw state_dict and wrapped checkpoint formats
    state_dict = checkpoint.get("model_state_dict", checkpoint)
    model.load_state_dict(state_dict, strict=True)

    model.eval()
    print("Model loaded successfully.")
    return model

# ----------------------------
# Inference
# ----------------------------
def predict_image(loaded_model, pil_image: Image.Image):
    """
    Perform inference on a PIL image and return class confidences.
    """
    if pil_image.mode != "RGB":
        pil_image = pil_image.convert("RGB")

    input_tensor = (
        base_inference_transform(pil_image)
        .unsqueeze(0)
        .to(DEVICE)
    )

    start_time = time.time()

    with torch.no_grad():
        output = loaded_model(input_tensor)
        probabilities = F.softmax(output[0], dim=0)

    inference_ms = (time.time() - start_time) * 1000

    confidences = {
        CLASS_NAMES[i]: float(probabilities[i].item())
        for i in range(NUM_CLASSES)
    }

    # Optional debugging metric (harmless for clients)
    confidences["_inference_ms"] = round(inference_ms, 2)

    return confidences
