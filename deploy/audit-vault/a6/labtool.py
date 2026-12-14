"""Test helper (lab stream only): send a crafted batch with the lab shipper's certificate.
  labtool.py send FILE_ID OFFSET TEXT        (TEXT gets a trailing newline)"""

import json
import os
import sys

from common import Client, b64e, env_int

c = Client(os.environ.get("A6_VAULT_HOST", "vault"), env_int("A6_VAULT_PORT", 8443), name="shipper-lab")
if sys.argv[1] == "send":
	fid, off, text = sys.argv[2], int(sys.argv[3]), sys.argv[4]
	print(json.dumps(c.call("POST", "/ingest", {"stream": os.environ.get("A6_STREAM", "lab"), "batches": [
		{"kind": "data", "file_id": fid, "offset": off, "data": b64e((text + "\n").encode())}]})))
elif sys.argv[1] == "close":  # FILE_ID FINAL_SIZE: end of a crafted file, so the lab stream can seal past it
	print(json.dumps(c.call("POST", "/ingest", {"stream": os.environ.get("A6_STREAM", "lab"), "batches": [
		{"kind": "close", "file_id": sys.argv[2], "final_size": int(sys.argv[3])}]})))
elif sys.argv[1] == "send-as":  # try to write into another stream with this certificate (must be refused)
	try:
		print(json.dumps(c.call("POST", "/ingest", {"stream": sys.argv[2], "batches": []})))
	except RuntimeError as e:
		print(json.dumps({"refused": str(e)}))
