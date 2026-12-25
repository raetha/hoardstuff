set -e
python3 -m venv ~/v && ~/v/bin/pip install -q opencv-python-headless numpy requests
if [ "$1" = early ]; then ~/v/bin/pip install -q torch --index-url https://download.pytorch.org/whl/cpu; time ~/v/bin/python lab/early.py 700; fi
if [ "$1" = same ]; then time ~/v/bin/python lab/same.py 200; fi
