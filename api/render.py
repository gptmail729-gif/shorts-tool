from http.server import BaseHTTPRequestHandler
import json,sys,os,base64
sys.path.insert(0,os.path.dirname(__file__))
from engine import parse_guide,render
class handler(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            n=int(self.headers.get("content-length",0)); req=json.loads(self.rfile.read(n) or b"{}")
            if req.get("url"):
                guide=parse_guide(req["url"].strip())
            else:
                colors=[]
                for line in (req.get("manual") or "").splitlines():
                    p=[x.strip() for x in line.split("|")]
                    if len(p)>=3: colors.append({"name":p[0],"why":p[1],"image":p[2]})
                guide={"title":req.get("title") or "Shoe Color Guide","url":"https://shoematch.io","colors":colors,"avoid":[],"hero":colors[0]["image"] if colors else ""}
            data,meta=render(guide)
            if len(data)>3300000: raise ValueError(f"Video too large ({len(data)//1048576}MB) for free hosting limit; try fewer colors")
            body=json.dumps({"mp4":base64.b64encode(data).decode(),**meta}).encode(); code=200
        except Exception as e:
            body=json.dumps({"error":str(e)}).encode(); code=500
        self.send_response(code); self.send_header("content-type","application/json"); self.end_headers(); self.wfile.write(body)
