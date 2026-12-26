set -e
python3 -m venv ~/v && ~/v/bin/pip install -q opencv-python-headless numpy requests
time ~/v/bin/python lab/whole.py
