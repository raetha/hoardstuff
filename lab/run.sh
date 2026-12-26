set -e
python3 -m venv ~/v && ~/v/bin/pip install -q opencv-python-headless numpy requests
if [ "$1" = same ]; then time ~/v/bin/python lab/whole.py; fi
