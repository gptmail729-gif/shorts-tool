from http.server import BaseHTTPRequestHandler
import json,sys,os
sys.path.insert(0,os.path.dirname(__file__))
from engine import guides_list
class handler(BaseHTTPRequestHandler):
    def do_GET(self):
        try: body=json.dumps({"guides":guides_list()}).encode(); code=200
        except Exception as e: body=json.dumps({"error":str(e)}).encode(); code=500
        self.send_response(code); self.send_header("content-type","application/json"); self.end_headers(); self.wfile.write(body)
