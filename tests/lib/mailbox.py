"""A mail server for tests: accepts everything and keeps it in memory. Nothing leaves this machine."""
import email
import socketserver
import threading
import time


def text_of(data):
	return "".join(p.get_payload(decode=True).decode(errors="replace") for p in email.message_from_bytes(data).walk()
	               if p.get_content_maintype() == "text")


class Mailbox:
	def __enter__(self):
		box = self
		self.messages = []  # (recipients, text)

		class Handler(socketserver.StreamRequestHandler):
			def handle(self):
				say = lambda t: self.wfile.write(t.encode() + b"\r\n")  # noqa: E731
				say("220 test")
				to = []
				while line := self.rfile.readline():
					cmd = line.decode(errors="replace").strip()
					verb = cmd[:4].upper()
					if verb == "RCPT":
						to.append(cmd.split("<")[1].split(">")[0])
					if verb == "DATA":
						say("354 go")
						data = b""
						while (row := self.rfile.readline()) not in (b".\r\n", b""):
							data += row
						box.messages.append((to, text_of(data)))
						to = []
					if verb == "QUIT":
						return say("221 bye")
					say("250 ok")

		socketserver.ThreadingTCPServer.allow_reuse_address = True
		self.server = socketserver.ThreadingTCPServer(("0.0.0.0", 0), Handler)
		self.server.daemon_threads = True
		self.port = self.server.server_address[1]
		threading.Thread(target=self.server.serve_forever, daemon=True).start()
		return self

	def __exit__(self, *a):
		self.server.shutdown()
		self.server.server_close()

	def wait(self, n=1, timeout=45):
		end = time.time() + timeout
		while len(self.messages) < n and time.time() < end:
			time.sleep(0.3)
		return list(self.messages)
