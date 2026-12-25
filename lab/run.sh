set -e
python3 -m venv ~/v && ~/v/bin/pip install -q opencv-python-headless numpy requests
~/v/bin/python lab/look.py
