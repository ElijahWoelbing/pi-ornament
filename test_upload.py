"""Run with: python3 test_upload.py"""
import tempfile
from pathlib import Path

import upload

upload.IMAGE_DIR = Path(tempfile.mkdtemp())

# Two uploads in the same second get different names
first, second = upload.new_filename("image.jpg"), upload.new_filename("image.jpg")
assert first != second, (first, second)

# Names from the network can't leave the folder or pick their own type
assert "/" not in upload.new_filename("../../etc/passwd.jpg")
assert upload.new_filename("x.php") is None
assert upload.new_filename(".jpg") is None

# Only finished images in the folder can be served or deleted
assert upload.existing_image("../upload.py") is None
assert upload.existing_image(f".{first}.part") is None

print("ok")
