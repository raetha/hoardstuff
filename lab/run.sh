set -e
python3 -m venv ~/v && ~/v/bin/pip install -q opencv-python-headless numpy requests && ~/v/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu
time ~/v/bin/python lab/small.py
time ~/v/bin/python lab/early.py 700
